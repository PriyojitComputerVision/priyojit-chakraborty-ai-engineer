"""Set the admin username and PBKDF2 password hash in the local .env file.

    uv run python -m scripts.set_admin_password --username you@example.com

The password is read without echo (or from stdin when piped) and only its
salted PBKDF2-SHA256 hash is written to .env, which is git-ignored.
"""

import argparse
import getpass
import logging
import sys
from pathlib import Path

from app.admin import hash_password
from app.logging_config import configure_logging
from app.settings import PROJECT_ROOT

logger = logging.getLogger(__name__)

ENV_PATH = PROJECT_ROOT / ".env"


def upsert_env(path: Path, values: dict[str, str]) -> None:
    lines = (
        path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    )
    remaining = dict(values)
    updated = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            updated.append(f"{key}={remaining.pop(key)}")
        else:
            updated.append(line)
    updated.extend(f"{key}={value}" for key, value in remaining.items())
    path.write_text("\n".join(updated) + "\n", encoding="utf-8")


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--username", required=True)
    arguments = parser.parse_args()
    if sys.stdin.isatty():
        password = getpass.getpass("Admin password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match.")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    if len(password) < 8:
        sys.exit("Use at least 8 characters.")
    upsert_env(
        ENV_PATH,
        {
            "ADMIN_USERNAME": arguments.username.strip(),
            "ADMIN_PASSWORD_HASH": hash_password(password),
        },
    )
    logger.info(
        f"Admin credentials saved to {ENV_PATH.name} (password stored as a "
        "hash)."
    )


if __name__ == "__main__":
    main()
