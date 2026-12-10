"""Print recent contact-form messages.

    uv run python -m scripts.list_contacts [--limit 20]
"""

import argparse
import logging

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
    for item in messages:
        mark = "emailed" if item["notified"] else "stored"
        logger.info(f"#{item['id']}  {item['created_at']:%Y-%m-%d %H:%M}  [{mark}]")
        logger.info(f"  From: {item['name']} <{item['email']}>")
        logger.info("  " + item["message"].replace("\n", "\n  "))


if __name__ == "__main__":
    main()
