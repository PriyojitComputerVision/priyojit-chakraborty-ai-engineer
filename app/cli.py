import argparse
import ipaddress
import logging
import os
import webbrowser

import uvicorn

from app.logging_config import configure_logging

logger = logging.getLogger(__name__)


class BrowserOpeningServer(uvicorn.Server):
    def __init__(
        self,
        config: uvicorn.Config,
        url: str,
        open_browser: bool = True,
    ) -> None:
        super().__init__(config)
        self.url = url
        self.open_browser = open_browser

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self.open_browser:
            logger.info(
                f"Resume site is running at {self.url}. Press Ctrl+C to stop."
            )
            if not webbrowser.open(self.url, new=2):
                logger.warning(
                    "Could not open a browser automatically; visit %s",
                    self.url,
                )


def _is_wildcard(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the resume website and API."
    )
    parser.add_argument("--host", default="127.0.0.1")
    # Render (and most PaaS hosts) tell the app which port to bind via $PORT.
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("PORT", "8000"))
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser after the server starts.",
    )
    arguments = parser.parse_args()
    configure_logging()

    # A wildcard bind (0.0.0.0 / ::) is not a URL a browser can open.
    browser_host = (
        "127.0.0.1" if _is_wildcard(arguments.host) else arguments.host
    )
    url = f"http://{browser_host}:{arguments.port}"
    config = uvicorn.Config(
        "app.main:app",
        host=arguments.host,
        port=arguments.port,
        # Behind Render's TLS proxy: trust X-Forwarded-Proto/For so the app
        # sees https/wss (needed for the same-origin WebSocket check and secure
        # cookies).
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        # Keep our redacting log setup instead of uvicorn's default handlers.
        log_config=None,
        # Don't announce the server software ("server: uvicorn", which Render
        # shows as x-render-origin-server); it only helps someone fingerprint
        # it.
        server_header=False,
    )
    BrowserOpeningServer(
        config, url, open_browser=not arguments.no_browser
    ).run()
