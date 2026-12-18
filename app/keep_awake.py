"""Keep the free Render instance awake by pinging the site's own public URL.

Render's free plan puts a web service to sleep after 15 minutes without inbound
traffic, and the next visitor then waits about 50 s while it starts again. The
GitHub Actions keep-awake workflow pings /api/health every 5 minutes, but
GitHub often delays or drops scheduled runs, so on its own it lets the site
sleep.

While the app runs it pings itself every KEEP_AWAKE_INTERVAL_SECONDS (10
minutes) through its public URL (RENDER_EXTERNAL_URL, which Render sets), so
the request goes out and comes back in through Render's proxy and counts as
traffic. /api/health touches neither the database nor the LLM, so a ping costs
nothing against the daily budget. Off when RENDER_EXTERNAL_URL is unset (local
runs and tests) or KEEP_AWAKE_ENABLED=false.
"""

import asyncio
import logging
import os

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = "keep-awake (self)"


def keep_awake_url() -> str:
    base = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    return f"{base}/api/health" if base.startswith("https://") else ""


async def ping(client: httpx.AsyncClient, url: str) -> bool:
    try:
        response = await client.get(url, headers={"User-Agent": USER_AGENT})
    except httpx.HTTPError as error:
        logger.warning("Keep-awake ping failed: %s", type(error).__name__)
        return False
    if response.status_code != 200:
        logger.warning(
            "Keep-awake ping returned HTTP %s.", response.status_code
        )
        return False
    return True


async def keep_awake(url: str, interval_seconds: float) -> None:
    """Ping ``url`` every ``interval_seconds`` until cancelled (shutdown)."""
    async with httpx.AsyncClient(
        timeout=30.0, follow_redirects=False
    ) as client:
        while True:
            await asyncio.sleep(interval_seconds)
            await ping(client, url)


def start_keep_awake(
    enabled: bool, interval_seconds: float
) -> asyncio.Task[None] | None:
    url = keep_awake_url()
    if not enabled or not url:
        return None
    logger.info("Keep-awake: pinging the site every %d s.", interval_seconds)
    return asyncio.create_task(
        keep_awake(url, interval_seconds), name="keep-awake"
    )
