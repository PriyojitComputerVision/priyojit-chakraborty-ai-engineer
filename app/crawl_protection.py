"""Keep crawlers and scrapers away from the site's data.

robots.txt only *asks* bots to stay away, so the rules are also enforced:

* robots.txt: AI-training and scraping bots are disallowed everywhere. Search
  engines may index the home page only (or nothing, when ALLOW_SEARCH_INDEXING
  is false). The API, admin, PDF and certificate routes are always disallowed.
* X-Robots-Tag on every response: data routes are ``noindex, nofollow,
  noarchive, nosnippet`` and the home page is ``noarchive, noai, noimageai``
  (findable, never cached or used for AI training).
* Known AI crawlers and scraping clients get HTTP 403, robots.txt aside.
"""

import re

AI_CRAWLERS = (
    "GPTBot",
    "ChatGPT-User",
    "OAI-SearchBot",
    "ClaudeBot",
    "Claude-Web",
    "anthropic-ai",
    "Claude-SearchBot",
    "Claude-User",
    "CCBot",
    "Google-Extended",
    "GoogleOther",
    "Applebot-Extended",
    "PerplexityBot",
    "Perplexity-User",
    "Bytespider",
    "Amazonbot",
    "meta-externalagent",
    "meta-externalfetcher",
    "FacebookBot",
    "Diffbot",
    "cohere-ai",
    "cohere-training-data-crawler",
    "omgili",
    "omgilibot",
    "YouBot",
    "AI2Bot",
    "Ai2Bot-Dolma",
    "ImagesiftBot",
    "PetalBot",
    "Timpibot",
    "DuckAssistBot",
    "MistralAI-User",
    "img2dataset",
    "Scrapy",
)
# SEO and data-harvesting crawlers: disallowed in robots.txt and blocked.
SEO_SCRAPERS = (
    "AhrefsBot",
    "SemrushBot",
    "MJ12bot",
    "DotBot",
    "BLEXBot",
    "DataForSeoBot",
    "SeekportBot",
    "MegaIndex",
    "serpstatbot",
)
# Generic HTTP libraries and headless browsers: blocked from data routes only
# (robots.txt means nothing to them).
HTTP_CLIENTS = (
    "python-requests",
    "python-urllib",
    "aiohttp",
    "httpx",
    "Go-http-client",
    "node-fetch",
    "axios",
    "okhttp",
    "Wget",
    "libwww-perl",
    "HeadlessChrome",
    "PhantomJS",
)
SCRAPER_CLIENTS = SEO_SCRAPERS + HTTP_CLIENTS
_AI_PATTERN = re.compile(
    "|".join(re.escape(name) for name in AI_CRAWLERS), re.IGNORECASE
)
_SCRAPER_PATTERN = re.compile(
    "|".join(re.escape(name) for name in SCRAPER_CLIENTS), re.IGNORECASE
)

# robots.txt allows only the public pages and /static/ (so search engines can
# render the home page; it holds no data and is X-Robots-Tag noindex).
# Always reachable, so bots can read the rules and uptime checks keep working.
ALWAYS_ALLOWED = frozenset(
    {
        "/robots.txt",
        "/.well-known/security.txt",
        "/security.txt",
        "/api/health",
    }
)
PUBLIC_PAGES = frozenset({"/", "/sitemap.xml", "/privacy"})

NO_INDEX = (
    "noindex, nofollow, noarchive, nosnippet, noimageindex, noai, noimageai"
)
HOME_PAGE_TAG = "noarchive, noai, noimageai"


def is_ai_crawler(user_agent: str) -> bool:
    return bool(_AI_PATTERN.search(user_agent))


def is_scraper(user_agent: str) -> bool:
    return bool(_SCRAPER_PATTERN.search(user_agent))


STATIC_PREFIX = "/static/"
# Sec-Fetch-Dest values that mean "show this file as a page / embed it", as
# opposed to the page loading it as a script, stylesheet, image or font.
_DIRECT_VIEW_DESTS = frozenset(
    {"document", "iframe", "frame", "embed", "object"}
)


def is_direct_asset_view(path: str, fetch_dest: str, fetch_mode: str) -> bool:
    """True when a browser opens a static file directly (address bar, link,
    frame).

    The page's own <script>, <link> and <img> loads send Sec-Fetch-Dest
    script/style/image and are allowed. Requests without Sec-Fetch headers
    (social-preview bots fetching the og:image, search engines) are allowed
    too. The files still reach the browser that renders the page; this only
    stops them being opened or embedded on their own.
    """
    if not path.startswith(STATIC_PREFIX):
        return False
    return (
        fetch_dest.lower() in _DIRECT_VIEW_DESTS
        or fetch_mode.lower() == "navigate"
    )


def should_block(path: str, user_agent: str) -> bool:
    """403 for AI crawlers anywhere, and for scrapers/blank agents on data
    routes.
    """
    if path in ALWAYS_ALLOWED:
        return False
    if is_ai_crawler(user_agent):
        return True
    data_route = path not in PUBLIC_PAGES and not is_google_verification_file(
        path
    )
    return data_route and (not user_agent.strip() or is_scraper(user_agent))


# Google Search Console's HTML verification file (/google<16 hex>.html): always
# reachable, so Google's verifier is never turned away.
_GOOGLE_VERIFICATION_FILE = re.compile(r"/google[0-9a-f]{16}\.html")


def is_google_verification_file(path: str) -> bool:
    return bool(_GOOGLE_VERIFICATION_FILE.fullmatch(path))


def robots_tag(path: str, allow_indexing: bool) -> str:
    return HOME_PAGE_TAG if allow_indexing and path == "/" else NO_INDEX


def robots_txt(public_base_url: str, allow_indexing: bool) -> str:
    base = public_base_url.rstrip("/")
    lines = ["# AI-training and scraping bots: nothing here may be crawled."]
    lines += [f"User-agent: {name}" for name in AI_CRAWLERS + SEO_SCRAPERS]
    lines += ["Disallow: /", ""]
    lines += [
        "# Everyone else: the home page only; no data, API, PDF or admin."
    ]
    lines += ["User-agent: *"]
    if allow_indexing:
        # An allowlist, then "Disallow: /": private paths (admin, API) are kept
        # out without robots.txt naming them. The longest matching rule wins,
        # so "/" itself, the privacy page and the page's own CSS/JS stay
        # allowed.
        lines += [
            "Allow: /$",
            "Allow: /privacy$",
            "Allow: /sitemap.xml$",
            "Allow: /static/",
        ]
        lines += ["Disallow: /", "", f"Sitemap: {base}/sitemap.xml"]
    else:
        lines += ["Disallow: /"]
    return "\n".join(lines) + "\n"


def sitemap_xml(
    public_base_url: str, allow_indexing: bool, lastmod: str
) -> str:
    from html import escape

    urls = (
        f"<url><loc>{escape(public_base_url.rstrip('/'))}/</loc>"
        f"<lastmod>{lastmod}</lastmod><changefreq>monthly</changefreq>"
        "<priority>1.0</priority></url>"
        if allow_indexing
        else ""
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>\n"
    )
