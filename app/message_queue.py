"""In-process FIFO message queue for chat requests, with a dead-letter queue.

* **FIFO** – one queue for the whole site: questions are taken strictly in the
  order they arrived (first in, first out), whoever asked them. Every record
  gets a monotonically increasing offset; a visitor's position is the number of
  records that arrived before theirs and have not started yet.
* **Consumers** – N workers (``partitions``, kept as the setting's name) take
  records from the head of the queue, so N answers run in parallel while the
  start order stays FIFO.
* **Per-key order** – the session id is the record key. A worker holds the
  key's lock while it handles a record, and locks are granted in FIFO order, so
  one session's questions are still answered one after another, in order.
* **Backpressure** – the queue is bounded (``partitions`` ×
  ``max_queued_per_partition``); a full queue rejects the produce call instead
  of growing without limit.
* **Retries and a dead-letter queue** – a record whose handler raises is
  retried (``max_attempts``); one that still fails, or that waited longer than
  ``max_age_seconds`` (the visitor has most likely left), goes to the bounded
  dead-letter topic ``<topic>.dlq`` with the reason, and ``on_dead_letter``
  tells the producer (the visitor gets a reply instead of waiting forever). The
  dead-letter log keeps no record values or keys: only where and why.

The app runs a single process with in-memory agent state, so an in-process
queue is the right fit. ``MessageBroker`` is the seam for an external broker if
the app is ever scaled out.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


class QueueFullError(RuntimeError):
    pass


@dataclass
class Record:
    topic: str
    partition: (
        int  # always 0: a single FIFO queue (kept for the client's event)
    )
    offset: int
    key: str
    value: Any
    timestamp: float = field(default_factory=time.time)


@dataclass
class DeadLetter:
    record: Record
    reason: str  # "failed" or "expired"
    error_type: str
    attempts: int
    failed_at: float = field(default_factory=time.time)

    def summary(self) -> dict[str, Any]:
        """Safe to show: no key (session id) and no value (question)."""
        return {
            "topic": f"{self.record.topic}.dlq",
            "offset": self.record.offset,
            "reason": self.reason,
            "error_type": self.error_type,
            "attempts": self.attempts,
            "failed_at": round(self.failed_at, 3),
        }


Handler = Callable[[Record], Awaitable[None]]
DeadLetterHandler = Callable[[DeadLetter], Awaitable[None]]


class MessageBroker:
    def __init__(
        self,
        topic: str,
        handler: Handler,
        partitions: int = 4,
        max_queued_per_partition: int = 20,
        max_attempts: int = 2,
        retry_delay_seconds: float = 0.5,
        max_age_seconds: float | None = None,
        dead_letter_capacity: int = 100,
        on_dead_letter: DeadLetterHandler | None = None,
    ) -> None:
        if partitions <= 0 or max_queued_per_partition <= 0:
            raise ValueError("Consumers and queue capacity must be positive.")
        self.topic = topic
        self.handler = handler
        self.consumer_count = partitions
        self.capacity = partitions * max_queued_per_partition
        self.max_attempts = max(1, max_attempts)
        self.retry_delay = retry_delay_seconds
        self.max_age = max_age_seconds
        self.on_dead_letter = on_dead_letter
        self.dead_letters: deque[DeadLetter] = deque(
            maxlen=dead_letter_capacity
        )
        self.dead_letter_total = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[Record] | None = None
        self._consumers: list[asyncio.Task[None]] = []
        self._key_locks: dict[str, asyncio.Lock] = {}
        self._key_users: dict[str, int] = {}
        self.next_offset = 0
        self.started = 0  # records taken from the head of the queue
        self.committed = 0  # records finished (answered or dead-lettered)

    def _ensure_started(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is loop and all(
            not task.done() for task in self._consumers
        ):
            return
        # (Re)start the consumers on the current loop. This also covers test
        # clients that run each connection on a fresh event loop.
        self._loop = loop
        self._queue = asyncio.Queue(maxsize=self.capacity)
        self._key_locks.clear()
        self._key_users.clear()
        self.started = self.committed = self.next_offset
        self._consumers = [
            loop.create_task(
                self._consume(), name=f"{self.topic}-consumer-{index}"
            )
            for index in range(self.consumer_count)
        ]

    async def produce(self, key: str, value: Any) -> tuple[Record, int]:
        """Append a record; return it and how many records are ahead of it."""
        self._ensure_started()
        if self._queue is None:  # _ensure_started() always creates it
            raise RuntimeError(f"{self.topic} queue did not start.")
        if self._queue.full():
            raise QueueFullError(f"{self.topic} is at capacity.")
        record = Record(
            topic=self.topic,
            partition=0,
            offset=self.next_offset,
            key=key,
            value=value,
        )
        ahead = self._queue.qsize()  # waiting records that arrived earlier
        self.next_offset += 1
        # Claim the key's place now, in arrival order (FIFO per session).
        self._key_users[key] = self._key_users.get(key, 0) + 1
        self._queue.put_nowait(record)
        return record, ahead

    def position(self, record: Record) -> int:
        """Records that arrived earlier and have not started (0 = next or
        running).
        """
        return max(0, record.offset - self.started)

    async def _consume(self) -> None:
        if (
            self._queue is None
        ):  # started only by _ensure_started(), after the queue
            raise RuntimeError(f"{self.topic} queue did not start.")
        queue = self._queue
        while True:
            record = await queue.get()  # FIFO: the oldest waiting record
            self.started += 1
            lock = self._key_locks.setdefault(record.key, asyncio.Lock())
            try:
                async with (
                    lock
                ):  # an earlier turn of the same session finishes first
                    await self._deliver(record)
            finally:
                self.committed += 1
                remaining = self._key_users.get(record.key, 1) - 1
                if remaining <= 0:
                    self._key_users.pop(record.key, None)
                    if not lock.locked():
                        self._key_locks.pop(record.key, None)
                else:
                    self._key_users[record.key] = remaining
                queue.task_done()

    async def _deliver(self, record: Record) -> None:
        """Handle the record with retries; dead-letter it if they all fail."""
        if (
            self.max_age is not None
            and time.time() - record.timestamp > self.max_age
        ):
            await self._dead_letter(DeadLetter(record, "expired", "", 0))
            return
        for attempt in range(1, self.max_attempts + 1):
            try:
                await self.handler(record)
                return
            except Exception as error:
                logger.exception(
                    "Consumer failed on %s@%d (attempt %d of %d)",
                    self.topic,
                    record.offset,
                    attempt,
                    self.max_attempts,
                )
                if attempt == self.max_attempts:
                    await self._dead_letter(
                        DeadLetter(
                            record, "failed", type(error).__name__, attempt
                        )
                    )
                    return
                await asyncio.sleep(self.retry_delay * attempt)

    async def _dead_letter(self, letter: DeadLetter) -> None:
        self.dead_letters.append(letter)
        self.dead_letter_total += 1
        logger.warning("Dead-lettered %s", letter.summary())
        if self.on_dead_letter is not None:
            try:
                await self.on_dead_letter(letter)
            except Exception:
                logger.exception("Dead-letter handler failed.")

    def stats(self) -> dict[str, Any]:
        waiting = self._queue.qsize() if self._queue is not None else 0
        return {
            "topic": self.topic,
            "order": "fifo",
            "consumers": self.consumer_count,
            "capacity": self.capacity,
            "log_end_offset": self.next_offset,
            "waiting": waiting,
            "in_progress": self.started - self.committed,
            "committed": self.committed,
            "dead_letter": {
                "topic": f"{self.topic}.dlq",
                "total": self.dead_letter_total,
                "recent": [
                    letter.summary()
                    for letter in list(self.dead_letters)[-10:]
                ],
            },
        }
