"""Front-end scripts must parse on older mobile browsers.

Safari before iOS 16.4 can't parse regex lookbehind ((?<=...) / (?<!...)); one
such regex is a SyntaxError for the whole file, so on those iPhones nothing on
the page works (the chat won't even open).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOKBEHIND = re.compile(r"\(\?<[=!]")


def front_end_sources() -> list[Path]:
    return sorted((ROOT / "static").glob("*.js")) + sorted(
        (ROOT / "templates").glob("*.html")
    )


def test_front_end_has_no_regex_lookbehind() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in front_end_sources()
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        )
        if LOOKBEHIND.search(line)
    ]
    assert not offenders, f"Regex lookbehind breaks Safari < 16.4: {offenders}"
