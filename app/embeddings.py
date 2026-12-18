from array import array
from collections.abc import Sequence
from math import isfinite, sqrt
from time import sleep
from typing import Any

import requests
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from app.key_pool import KeyPool
from app.ttl_cache import TTLCache

# Query vectors are deterministic per (model, text); caching them saves one
# quota-limited embedding request for every repeated or re-searched question.
# float32 arrays (~8 KB per 2048-d vector) instead of Python lists (~80 KB)
# keep this cache tiny on a 512 MB host.
_QUERY_VECTOR_CACHE: TTLCache[array] = TTLCache(
    ttl_seconds=86_400, max_entries=512
)


class EmbeddingConfigurationError(RuntimeError):
    pass


class EmbeddingResponseError(ValueError):
    pass


class EmbeddingItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int = Field(ge=0)
    embedding: list[FiniteFloat] = Field(min_length=1)


class EmbeddingResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    data: list[EmbeddingItem] = Field(min_length=1)


class OpenRouterEmbeddings:
    """Generate vectors using OpenRouter's embeddings endpoint."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        site_url: str = "",
        site_name: str = "",
        dimension: int = 2048,
        timeout: float = 60.0,
        max_retries: int = 2,
        cache_ttl_seconds: float = 86_400,
        key_pool: KeyPool | None = None,
    ) -> None:
        if not api_key and not (key_pool is not None and len(key_pool)):
            raise EmbeddingConfigurationError(
                "Set OPENROUTER_API_KEY_1 (and optionally _2, _3) to use "
                "hosted embeddings."
            )
        if not 1 <= dimension <= 4000:
            raise ValueError(
                "Embedding dimensions must be between 1 and 4000."
            )
        if max_retries < 0:
            raise ValueError("Embedding retries must be zero or greater.")
        self.model = model
        self.site_url = site_url
        self.site_name = site_name
        self.timeout = timeout
        self.api_key = api_key
        self.dimension = dimension
        self.max_retries = max_retries
        self.cache_ttl_seconds = cache_ttl_seconds
        self.key_pool = key_pool

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        inputs: str | list[str] = texts[0] if len(texts) == 1 else list(texts)
        return self._vectors(self._request_embeddings(inputs), len(texts))

    def _post(
        self, api_key: str | None, inputs: str | list[str]
    ) -> requests.Response:
        return requests.post(
            url="https://openrouter.ai/api/v1/embeddings",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": self.site_url,
                "X-OpenRouter-Title": self.site_name,
            },
            json={
                "model": self.model,
                "input": inputs,
                "encoding_format": "float",
            },
            timeout=self.timeout,
        )

    def _should_retry(self, response: requests.Response, attempt: int) -> bool:
        return (
            response.status_code in {408, 425, 429, 500, 502, 503, 504}
            and attempt < self.max_retries
            and not _is_daily_quota_error(response)
        )

    def _next_key(self, attempt: int, key_failovers: int) -> str:
        """The key for this try, counted in the pool under why it is made."""
        if self.key_pool is None:
            return self.api_key
        first = attempt == 0 and key_failovers == len(self.key_pool) - 1
        kind = "embedding" if first else ("retry" if attempt else "key_switch")
        return self.key_pool.acquire(kind)

    def _fail_over(
        self, response: requests.Response, api_key: str, key_failovers: int
    ) -> bool:
        """After a 429, rest the key; True when the next key is to be tried
        at once."""
        if response.status_code != 429 or self.key_pool is None:
            return False
        # Per-day: the key is used up until 00:00 UTC; per-minute: it
        # rests. Either way the next key is tried at once.
        self.key_pool.note_rate_limited(api_key, response.text)
        return key_failovers > 0 and self.key_pool.usage().remaining > 0

    def _request_embeddings(
        self, inputs: str | list[str]
    ) -> requests.Response:
        """POST with retries; a key that hits its daily cap is skipped (each
        key fails over at most once)."""
        response = None
        key_failovers = (
            len(self.key_pool) - 1 if self.key_pool is not None else 0
        )
        attempt = 0
        while attempt <= self.max_retries:
            api_key = self._next_key(attempt, key_failovers)
            try:
                response = self._post(api_key, inputs)
            except requests.RequestException:
                if attempt >= self.max_retries:
                    raise
                _back_off(attempt)
                attempt += 1
                continue
            if self._fail_over(response, api_key, key_failovers):
                key_failovers -= 1
                continue
            if self._should_retry(response, attempt):
                _back_off(attempt)
                attempt += 1
                continue
            response.raise_for_status()
            break
        if response is None:
            raise RuntimeError("Embedding request ended without a response.")
        return response

    def _vectors(
        self, response: requests.Response, count: int
    ) -> list[list[float]]:
        """The response's vectors in input order, validated and normalized."""
        payload: Any = response.json()
        try:
            validated = EmbeddingResponse.model_validate(payload)
        except ValidationError:
            raise EmbeddingResponseError(
                "OpenRouter returned a malformed embeddings response."
            ) from None
        if len(validated.data) != count or {
            item.index for item in validated.data
        } != set(range(count)):
            raise EmbeddingResponseError(
                "OpenRouter returned an unexpected embeddings response."
            )
        data = sorted(validated.data, key=lambda item: item.index)
        vectors = [_normalize_vector(item.embedding) for item in data]
        dimensions = {len(vector) for vector in vectors}
        if dimensions != {self.dimension}:
            raise EmbeddingResponseError(
                f"OpenRouter must return {self.dimension}-dimensional vectors."
            )
        return vectors

    def _cached(self, key: tuple[str, int, str]) -> list[float] | None:
        """A cached query vector, or None (always None with no cache)."""
        if self.cache_ttl_seconds <= 0:
            return None
        cached = _QUERY_VECTOR_CACHE.get(key)
        return list(cached) if cached is not None else None

    def _cache(self, key: tuple[str, int, str], vector: list[float]) -> None:
        """Keep a query vector, when caching is on."""
        if self.cache_ttl_seconds > 0:
            _QUERY_VECTOR_CACHE.ttl_seconds = self.cache_ttl_seconds
            _QUERY_VECTOR_CACHE.set(key, array("f", vector))

    def embed_query(self, text: str) -> list[float]:
        key = (self.model, self.dimension, " ".join(text.split()))
        cached = self._cached(key)
        if cached is not None:
            return cached
        vector = self.embed_documents([text])[0]
        self._cache(key, vector)
        return vector

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        """Several queries in one request (cached ones are reused), for
        decomposed questions: one embedding call however many parts."""
        keys = [
            (self.model, self.dimension, " ".join(text.split()))
            for text in texts
        ]
        vectors = [self._cached(key) for key in keys]
        missing = [i for i, vector in enumerate(vectors) if vector is None]
        if missing:
            fresh = self.embed_documents([texts[index] for index in missing])
            for index, vector in zip(missing, fresh, strict=True):
                vectors[index] = vector
                self._cache(keys[index], vector)
        return [vector for vector in vectors if vector is not None]


def clear_query_vector_cache() -> None:
    _QUERY_VECTOR_CACHE.clear()


def _is_daily_quota_error(response: requests.Response) -> bool:
    """OpenRouter's free-tier daily cap resets at midnight UTC; retrying is
    futile.
    """
    return response.status_code == 429 and "per-day" in response.text


def _back_off(attempt: int) -> None:
    """Wait before a retry: 0.5 s, doubling, at most 4 s."""
    sleep(min(0.5 * (2**attempt), 4.0))


def _float_list(value: Any) -> list[float]:
    """The vector as floats; ValueError when it is empty or not numbers."""
    if not isinstance(value, list) or not value:
        raise ValueError("The embedding service returned an empty vector.")
    if not all(isinstance(item, (int, float)) for item in value):
        raise ValueError("The embedding service returned a malformed vector.")
    return [float(item) for item in value]


def _normalize_vector(value: Any) -> list[float]:
    vector = _float_list(value)
    if len(vector) > 4000:
        raise ValueError(
            "Embedding dimensions exceed the PostgreSQL halfvec index limit."
        )
    magnitude = sqrt(sum(item * item for item in vector))
    if not isfinite(magnitude) or magnitude == 0:
        raise ValueError(
            "The embedding service returned a zero or non-finite vector."
        )
    return [item / magnitude for item in vector]
