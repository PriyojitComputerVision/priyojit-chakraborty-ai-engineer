"""Shared logging setup for the server and CLI scripts (LOG_LEVEL, default
INFO).

Every line goes through ``RedactingFormatter``, so emails, phone numbers,
credentials, API keys, signed-URL parameters and full client IPs never reach
the logs (Render keeps them).
"""

import logging
import os
import sys

from app.log_redaction import RedactingFormatter

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def configure_logging(level: str | None = None) -> None:
    handler = logging.StreamHandler(
        sys.stderr
    )  # stdout stays free for data output
    handler.setFormatter(
        RedactingFormatter(LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    )
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel((level or os.environ.get("LOG_LEVEL") or "INFO").upper())
    # uvicorn's loggers propagate here (cli.py passes log_config=None), so the
    # access log is redacted too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
