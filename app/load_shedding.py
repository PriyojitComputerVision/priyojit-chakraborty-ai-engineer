"""Memory-aware load shedding for small hosts (Render free tier: 512 MB RAM).

Running out of memory gets the whole process killed and restarted, which drops
every visitor's conversation. It is far better to refuse *new* expensive work
early with HTTP 429 + Retry-After, while the page and in-flight answers keep
working:

* expensive routes (chat, contact, resume upload) are refused when the process
  resident set size (RSS) crosses MEMORY_SOFT_LIMIT_MB (default 420 of 512 MB);
* the refused attempt does not consume one of the visitor's 5 questions;
* concurrency is bounded separately by the chat queue's partitions.
"""

import gc
import os
import sys

from app.settings import Settings

OVERLOAD_MESSAGE = (
    "Unfortunately, the assistant is handling more requests than this small "
    "server can take right now. Your question was not counted. Please try "
    "again in about {seconds} seconds, or contact Priyojit directly."
)
SHED_PATH_PREFIXES = ("/api/chat", "/api/contact", "/admin/resume")


def current_rss_mb() -> float | None:
    """Resident memory of this process in MB (Linux /proc; None elsewhere)."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            resident_pages = int(handle.read().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return resident_pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)


def overloaded(settings: Settings) -> bool:
    rss = current_rss_mb()
    if rss is None or rss < settings.memory_soft_limit_mb:
        return False
    gc.collect()  # reclaim garbage before refusing work
    rss = current_rss_mb()
    return rss is not None and rss >= settings.memory_soft_limit_mb


def overload_message(settings: Settings) -> str:
    return OVERLOAD_MESSAGE.format(
        seconds=settings.overload_retry_after_seconds
    )


def should_shed(path: str) -> bool:
    return path.startswith(SHED_PATH_PREFIXES)
