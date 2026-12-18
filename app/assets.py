"""Cache-busting URLs for static assets: /static/app.js?v=<content hash>.

The hash changes whenever the file changes, so after a deploy browsers fetch
the new script or stylesheet instead of reusing an old cached copy.
"""

import functools
import hashlib
import re

from app.settings import PROJECT_ROOT

STATIC_DIR = PROJECT_ROOT / "static"
_ASSET_LINK = re.compile(r"""(["'])/static/([\w.-]+\.(?:js|css))\1""")


@functools.lru_cache(maxsize=32)
def _content_hash(name: str, modified_ns: int) -> str:
    del (
        modified_ns
    )  # part of the cache key only: a changed file gets a new hash
    return hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:12]


def asset_url(name: str) -> str:
    """URL for a file in static/, versioned by its content."""
    path = STATIC_DIR / name
    try:
        version = _content_hash(name, path.stat().st_mtime_ns)
    except OSError:
        return f"/static/{name}"
    return f"/static/{name}?v={version}"


def version_asset_links(html: str) -> str:
    """Add ?v=<hash> to every quoted /static/*.js and /static/*.css link."""
    return _ASSET_LINK.sub(
        lambda match: (
            f"{match.group(1)}{asset_url(match.group(2))}{match.group(1)}"
        ),
        html,
    )
