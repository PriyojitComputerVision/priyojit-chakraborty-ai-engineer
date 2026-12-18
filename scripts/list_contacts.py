"""Print recent contact-form messages (to stdout, never to the logs).

    uv run python -m scripts.list_contacts [--limit 20]

Messages contain visitors' names and emails, so they are written to stdout as
the command's output instead of going through logging (which is redacted and
may be collected by the host).
"""

import argparse
import logging
import sys

from app.contact import list_contact_messages
from app.logging_config import configure_logging
from app.settings import Settings

logger = logging.getLogger(__name__)


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="List contact-form messages.")
    parser.add_argument("--limit", type=int, default=20)
    arguments = parser.parse_args()
    messages = list_contact_messages(Settings(), arguments.limit)
    if not messages:
        logger.info("No contact messages yet.")
        return
    lines: list[str] = []
    for item in messages:
        mark = "emailed" if item["notified"] else "stored"
        lines.append(
            f"#{item['id']}  {item['created_at']:%Y-%m-%d %H:%M}  [{mark}]"
        )
        lines.append(f"  From: {item['name']} <{item['email']}>")
        lines.append("  " + item["message"].replace("\n", "\n  "))
    sys.stdout.write("\n".join(lines) + "\n")
    logger.info("Listed %d contact message(s).", len(messages))


if __name__ == "__main__":
    main()
