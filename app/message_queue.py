"""Kafka-style, in-process message log for chat requests.

Concepts mirrored from Kafka:

* **Topic / partitions** – ``chat.requests`` is split into N partitions.
* **Keyed records** – the session id is the record key; ``hash(key) % N`` picks
  the partition, so one session's turns are processed strictly in order while
  different sessions run in parallel.
* **Consumer group** – one consumer per partition (the group's members). A
  partition is never consumed by two workers, so ordering holds.
* **Offsets** – every record gets a monotonically increasing per-partition
  offset; the consumer commits it after the handler finishes. ``lag`` =
  produced - committed is the queue depth used for the user's position.
* **Backpressure** – partitions are bounded; a full partition rejects the
  produce call instead of growing without limit.

The app runs a single worker with in-memory agent state, so an in-process log is
the right fit. ``MessageBroker`` is the seam for an external broker (for example
aiokafka with a reply topic) if the app is ever scaled out.
"""

import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


class QueueFullError(RuntimeError):
    pass


@dataclass
class Record:
    topic: str
    partition: int
    offset: int
    key: str
    value: Any
    timestamp: float = field(default_factory=time.time)


@dataclass
class PartitionState:
    queue: asyncio.Queue[Record]
    next_offset: int = 0
    committed_offset: int = -1

    @property
    def lag(self) -> int:
        return self.next_offset - 1 - self.committed_offset


Handler = Callable[[Record], Awaitable[None]]


class MessageBroker:
    def __init__(
        self,
        topic: str,
        handler: Handler,
        partitions: int = 4,
        max_queued_per_partition: int = 20,
    ) -> None:
        if partitions <= 0 or max_queued_per_partition <= 0:
            raise ValueError("Partitions and partition capacity must be positive.")
        self.topic = topic
        self.handler = handler
        self.partition_count = partitions
        self.max_queued = max_queued_per_partition
        self._loop: asyncio.AbstractEventLoop | None = None
        self._partitions: list[PartitionState] = []
        self._consumers: list[asyncio.Task[None]] = []

    def partition_for(self, key: str) -> int:
        digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, "big") % self.partition_count

    def _ensure_started(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is loop and all(not task.done() for task in self._consumers):
            return
        # (Re)start the consumer group on the current loop. This also covers test
        # clients that run each connection on a fresh event loop.
        self._loop = loop
        self._partitions = [
            PartitionState(queue=asyncio.Queue(maxsize=self.max_queued))
            for _ in range(self.partition_count)
        ]
        self._consumers = [
            loop.create_task(self._consume(index), name=f"{self.topic}-consumer-{index}")
            for index in range(self.partition_count)
        ]

    async def produce(self, key: str, value: Any) -> tuple[Record, int]:
        """Append a record; return it with the number of records ahead of it."""
        self._ensure_started()
        partition_index = self.partition_for(key)
        state = self._partitions[partition_index]
        if state.queue.full():
            raise QueueFullError(f"{self.topic}[{partition_index}] is at capacity.")
        record = Record(
            topic=self.topic,
            partition=partition_index,
            offset=state.next_offset,
            key=key,
            value=value,
        )
        ahead = state.lag
        state.next_offset += 1
        state.queue.put_nowait(record)
        return record, ahead

    def position(self, record: Record) -> int:
        """Records still ahead of ``record`` in its partition (0 = being processed)."""
        state = self._partitions[record.partition]
        return max(0, record.offset - state.committed_offset - 1)

    async def _consume(self, partition_index: int) -> None:
        state = self._partitions[partition_index]
        while True:
            record = await state.queue.get()
            try:
                await self.handler(record)
            except Exception:
                logger.exception(
                    "Consumer failed on %s[%d]@%d", self.topic, record.partition, record.offset
                )
            finally:
                state.committed_offset = record.offset
                state.queue.task_done()

    def stats(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "partitions": [
                {
                    "partition": index,
                    "log_end_offset": state.next_offset,
                    "committed_offset": state.committed_offset,
                    "lag": state.lag,
                }
                for index, state in enumerate(self._partitions)
            ],
        }
