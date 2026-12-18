import asyncio

import httpx
import pytest

import app.keep_awake as keep_awake_module
from app.crawl_protection import should_block
from app.settings import Settings


def test_the_ping_url_comes_from_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://example.onrender.com/")
    assert (
        keep_awake_module.keep_awake_url()
        == "https://example.onrender.com/api/health"
    )
    monkeypatch.delenv("RENDER_EXTERNAL_URL")
    assert (
        keep_awake_module.keep_awake_url() == ""
    )  # local runs and tests: off
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "http://127.0.0.1:8000")
    assert (
        keep_awake_module.keep_awake_url() == ""
    )  # only the public https URL


def test_keep_awake_is_off_without_a_url_or_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    assert keep_awake_module.start_keep_awake(True, 600) is None
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://example.onrender.com")
    assert keep_awake_module.start_keep_awake(False, 600) is None
    settings = Settings()
    assert settings.keep_awake_enabled is True
    # Render sleeps after 15 idle minutes, so the interval stays below that.
    assert settings.keep_awake_interval_seconds == 600
    with pytest.raises(ValueError):
        Settings(keep_awake_interval_seconds=900)


def test_the_loop_pings_health_on_schedule_and_survives_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str]] = []
    answers = iter([500, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers["user-agent"]))
        return httpx.Response(next(answers, 200))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        keep_awake_module.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) > 3:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(keep_awake_module.asyncio, "sleep", fake_sleep)
    url = "https://example.onrender.com/api/health"
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(keep_awake_module.keep_awake(url, 600))
    assert sleeps[:3] == [600, 600, 600]
    assert (
        seen == [(url, "keep-awake (self)")] * 3
    )  # a failed ping doesn't stop it
    # The crawler filter lets the ping through.
    assert not should_block("/api/health", keep_awake_module.USER_AGENT)
