"""The "Page not found" (404) and "Not allowed" (403) pages a browser sees.

Bruno, the family's bouncer (the same one who turns away wrong passwords in the
sign-in popup), stands at the door and says which it is: "Are you lost? Wrong
page: 404" or, angrily, "HEY! Are you lost? Not allowed: 403". Then he walks
the visitor to the home page: after ``STOP_PAGE_REDIRECT_SECONDS`` the page
goes there by itself (a meta refresh, so it works without JavaScript and needs
no inline script), with a countdown, and a button to go now. The status stays
404/403, so search engines don't index the page.

Used for a page that doesn't exist (any unknown address opened in a browser;
API calls keep their JSON errors) and for opening /admin directly without being
signed in: the admin signs in from the lock button on the home page instead.
static/admin-agent.js draws him and runs the countdown; his words are in the
HTML, so they read fine without JavaScript.
"""

from html import escape

from fastapi import status
from fastapi.responses import HTMLResponse

from app.assets import asset_url

HOME = "/"  # fixed: the redirect never goes anywhere else
DEFAULT_REDIRECT_SECONDS = 10

NOT_FOUND_TITLE = "Page not found"
BRUNO_WRONG_PAGE = (
    "Bruno, security. Are you lost? Wrong page: 404. There's nothing at this "
    "address, and you're not allowed to wander around here."
)
BRUNO_GUIDES_HOME = (
    "Don't worry, follow me: I'll walk you to the home page. You can read the "
    "resume there or ask the assistant anything about it."
)
NOT_ALLOWED_TITLE = "Not allowed"
# Someone trying the admin area without signing in: Bruno is angry about it.
BRUNO_NOT_ALLOWED = (
    "Bruno, security. HEY! Are you lost? Not allowed: 403. This is the "
    "owner's private office and you have no business trying to open it "
    "directly. I've seen you."
)
BRUNO_ESCORTS_HOME = (
    "Out, NOW! I'm escorting you to the home page. Read the resume there like "
    "everyone else."
)


def _bruno(lines: tuple[str, ...], angry: bool = False) -> str:
    """Bruno at the door, in the same office markup as the admin pages; angry
    (red bubble, a shake) when someone tries the admin area without signing in.
    """
    mood = " office-angry" if angry else ""
    bubbles = "".join(
        "<p class='office-line office-line-bouncer'><strong>Bruno · "
        "Security</strong>"
        f"<span class='office-text'>{escape(line)}</span></p>"
        for line in lines
    )
    return (
        f"<aside class='office office-door has-bouncer{mood}' id='office' "
        "data-scene='door' aria-live='polite' aria-label='Bruno, "
        "security'><div class='office-stage'><span class='office-figure "
        "office-bouncer' data-figure='bouncer'></span><span "
        "class='office-props' aria-hidden='true'></span></div><div "
        f"class='office-bubbles'>{bubbles}</div></aside>"
    )


def _page(
    code: int,
    title: str,
    lines: tuple[str, ...],
    seconds: int,
    angry: bool = False,
) -> HTMLResponse:
    icon = "🛑" if angry else "🚫"
    seconds = max(1, int(seconds))
    return HTMLResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta "
        "name='viewport' content='width=device-width, "
        "initial-scale=1'><meta name='robots' content='noindex'><meta "
        f"http-equiv='refresh' content='{seconds};url={HOME}'><title>{code} "
        f"{escape(title)} | Priyojit Chakraborty</title><link "
        f"rel='stylesheet' href='{asset_url('admin.css')}'><script "
        f"src='{asset_url('text-prefs.js')}'></script><script "
        f"src='{asset_url('admin-agent.js')}' defer></script></head><body>"
        "<main class='admin privacy stop-page'><p class='stop-code' "
        f"aria-hidden='true'>{code}</p><h1>{icon} "
        f"{escape(title)}</h1>{_bruno(lines, angry)}<p class='stop-redirect' "
        f"data-redirect-seconds='{seconds}'>Taking you to the home page in "
        f"<span data-countdown>{seconds}</span> seconds…</p><p><a "
        f"class='button' href='{HOME}'>← Go to the home page "
        "now</a></p></main></body></html>",
        status_code=code,
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
    )


def not_found_page(seconds: int = DEFAULT_REDIRECT_SECONDS) -> HTMLResponse:
    return _page(
        status.HTTP_404_NOT_FOUND,
        NOT_FOUND_TITLE,
        (BRUNO_WRONG_PAGE, BRUNO_GUIDES_HOME),
        seconds,
    )


def not_allowed_page(seconds: int = DEFAULT_REDIRECT_SECONDS) -> HTMLResponse:
    return _page(
        status.HTTP_403_FORBIDDEN,
        NOT_ALLOWED_TITLE,
        (BRUNO_NOT_ALLOWED, BRUNO_ESCORTS_HOME),
        seconds,
        angry=True,
    )
