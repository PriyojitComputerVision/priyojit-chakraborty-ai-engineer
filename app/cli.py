import argparse
import logging
import webbrowser

import uvicorn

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
            logger.info(f"Resume site is running at {self.url}. Press Ctrl+C to stop.")
            if not webbrowser.open(self.url, new=2):
                logger.warning(
                    "Could not open a browser automatically; visit %s", self.url
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the resume website and API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser after the server starts.",
    )
    arguments = parser.parse_args()

    browser_host = "127.0.0.1" if arguments.host == "0.0.0.0" else arguments.host
    url = f"http://{browser_host}:{arguments.port}"
    config = uvicorn.Config(
        "app.main:app",
        host=arguments.host,
        port=arguments.port,
    )
    BrowserOpeningServer(config, url, open_browser=not arguments.no_browser).run()
