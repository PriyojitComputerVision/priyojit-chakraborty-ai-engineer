"""Home page polish: collapsible sections, company logos, agent scenes, the
family.

These check the markup and scripts the browser needs; the look itself was
checked in a headless browser (desktop and a touch phone).
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
STYLES = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"
}


def test_sections_collapse_but_hero_and_contact_stay_open() -> None:
    sections = re.findall(r"<section [^>]*>", HTML)
    collapsible = [tag for tag in sections if "data-collapsible" in tag]
    assert len(collapsible) == 7
    for tag in sections:
        if (
            'class="hero' in tag
            or "contact-section" in tag
            or "chat-widget" in tag
        ):
            assert "data-collapsible" not in tag
    # Without JavaScript nothing is collapsed: the class is only added by the
    # script.
    assert "is-collapsed" not in HTML
    assert 'classList.add("is-collapsible")' in SCRIPT


def test_sections_open_on_scroll_or_arrow_and_highlight_on_hover() -> None:
    assert "IntersectionObserver" in SCRIPT
    assert 'el("button", "section-toggle")' in SCRIPT
    assert 'toggle.setAttribute("aria-expanded"' in SCRIPT
    # Jumps open the sections above the target first, so the target isn't
    # pushed down.
    assert (
        "function openSectionFor" in SCRIPT
        and "function openKeepingPlace" in SCRIPT
    )
    # Hover highlight only where a pointer can hover; touch gets 44px controls.
    assert (
        "@media (hover: hover)" in STYLES
        and "[data-collapsible]:hover" in STYLES
    )
    assert re.search(
        r"@media \(pointer: coarse\) \{\s*\.section-toggle \{ width: 44px; "
        r"height: 44px;",
        STYLES,
    )
    assert "prefers-reduced-motion" in STYLES


@pytest.mark.parametrize(
    ("company", "logo"),
    [
        ("EPAM Systems", "epam"),
        ("Accenture", "accenture"),
        ("Tata Consultancy Services", "tcs"),
    ],
)
def test_each_company_has_its_logo(company: str, logo: str) -> None:
    assert re.search(
        rf'<img class="company-logo" src="/static/logos/{logo}\.png" '
        rf'alt="{company} logo"[^>]*>'
        r"<h3>[^<]+</h3><p><strong "
        rf'class="timeline-company">{company}</strong>',
        HTML,
    )
    data = (ROOT / "static" / "logos" / f"{logo}.png").read_bytes()
    assert data.startswith(
        b"\x89PNG\r\n\x1a\n"
    )  # a plain PNG, not an SVG that could carry script
    response = TestClient(app).get(
        f"/static/logos/{logo}.png", headers=BROWSER
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_agent_cards_show_named_agents_at_work() -> None:
    for figure in ("coder", "tester", "bouncer"):
        assert f'data-agent-figure="{figure}"' in HTML
    for name in (
        "Cody, at the keyboard",
        "Tessa, on the checks",
        "Bruno, the bouncer",
    ):
        assert name in HTML
    for kind in ("coder", "tester", "certifier"):
        assert f'kind === "{kind}"' in SCRIPT
    assert "agent-role-mark" not in HTML + STYLES  # the old glyphs are gone


def test_certificate_agent_and_cards() -> None:
    assert 'data-agent-figure="certifier"' in HTML
    assert "Vera, the certificate agent" in HTML
    # Honest about the flow: certificates appear only after Priyojit approves
    # them.
    assert "Only the ones he approves appear here" in HTML
    assert (
        HTML.count('<span class="cert-item">') >= 8
    )  # fallback cards before the list loads
    assert (
        'el("span", "cert-icon")' in SCRIPT
        and 'el("span", "cert-arrow", "↗")' in SCRIPT
    )
    assert (
        ".cert-list span {" not in STYLES
    )  # the old pill rule would box the card parts


def test_agent_family_includes_the_new_agents() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    for member in (
        'id: "coder", kind: "coder", name: "Cody"',
        'id: "tester", kind: "tester", name: "Tessa"',
        'id: "certifier", kind: "certifier", name: "Vera"',
        (
            'id: "bouncer", kind: "bouncer", name: "Bruno", role: "Bouncer '
            'and security agent"'
        ),
    ):
        assert member in family
    assert len(re.findall(r'\bid: "', family)) == 17
    assert (
        ".family-line { display: grid; grid-template-columns: repeat(3, "
        "minmax(0, 1fr));" in STYLES
    )


def test_long_question_list_shows_a_few_then_view_all() -> None:
    assert (
        'id="faq-more" aria-controls="faq-list" aria-expanded="false" hidden'
        in HTML
    )
    assert "const FAQ_PREVIEW = 4;" in SCRIPT
    assert "trimQuestions();" in SCRIPT
    assert ".faq-button[hidden] { display: none; }" in STYLES


def test_chat_and_contact_fields_check_spelling_with_a_red_underline() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "templates" / "index.html").read_text(encoding="utf-8")
    css = (root / "static" / "styles.css").read_text(encoding="utf-8")
    for field in ('id="chat-input"', 'id="contact-message"'):
        tag = html[html.index(field) - 60 : html.index(">", html.index(field))]
        assert 'spellcheck="true"' in tag and 'lang="en"' in tag
    assert (
        "#chat-input::spelling-error" in css
        and "#chat-input::grammar-error" in css
    )
    assert (
        "underline wavy var(--c-e5484d)" in css
    )  # red in both views (scripts/theme_tokens.py)


def test_header_stays_on_screen_while_scrolling() -> None:
    # The header is sticky and never slides away, so its links work from
    # anywhere.
    assert "position: sticky;" in STYLES
    assert ".site-header.is-collapsed" not in STYLES
    assert 'siteHeader.classList.add("is-collapsed")' not in SCRIPT
    assert 'siteHeader.classList.toggle("is-scrolled", y > 24)' in SCRIPT


def test_back_to_top_shows_after_scrolling_and_hides_with_chat() -> None:
    tag = HTML[
        HTML.index('id="back-to-top"') - 40 : HTML.index(
            ">", HTML.index('id="back-to-top"')
        )
    ]
    assert 'href="#home"' in tag and 'aria-label="Back to top"' in tag
    assert 'backToTop.classList.toggle("is-visible"' in SCRIPT
    assert (
        'window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" })'
        in SCRIPT
    )
    assert ".back-to-top.is-visible" in STYLES
    assert "html.chat-is-open .back-to-top" in STYLES


def test_footer_shows_the_photo_instead_of_the_pc_wordmark() -> None:
    footer = HTML[
        HTML.index('<footer class="site-footer') : HTML.index("</footer>")
    ]
    assert 'class="wordmark wordmark-photo"' in footer
    assert 'src="/static/photo-192.jpg"' in footer and 'alt=""' in footer
    assert "aria-label=" in footer
    assert "PC<span>.</span>" not in HTML
    assert ".site-footer .wordmark-photo img" in STYLES


def test_voice_input_is_english_only_and_says_which_browsers_support_it() -> (
    None
):
    # The mic follows Send in the markup, so
    # querySelector('button[type="submit"]') and the visible order (box, mic,
    # Send) both hold.
    form = HTML.split('id="chat-form"', 1)[1].split("</form>", 1)[0]
    assert form.index('type="submit"') < form.index('id="chat-mic"')
    assert 'chatForm.querySelector("button")' not in SCRIPT
    note = re.search(r'<p class="chat-voice-note"[^>]*>([^<]*)</p>', HTML)
    assert note is not None
    for words in ("English only", "Chrome", "Edge", "Safari"):
        assert words in note.group(1)
    assert (
        "data-nosnippet"
        in HTML.split('class="chat-voice-note"', 1)[1].split(">", 1)[0]
    )
    # The icon is inline (no image file to download or crawl) and not
    # draggable.
    assert "<svg" in form and ".chat-mic svg { pointer-events: none" in STYLES
    # English recognition only, with the accent predicted from the browser.
    assert "function voiceLocale()" in SCRIPT and 'return "en-IN";' in SCRIPT
    assert "recognition.lang = voice.locale" in SCRIPT
    # Never sends on its own: only Enter (also while speaking) or the Send
    # button.
    voice_block = SCRIPT.split("// ---- Voice input", 1)[1].split(
        "// The chat lives", 1
    )[0]
    assert "askQuestion(" not in voice_block
    assert (
        voice_block.count("chatForm.requestSubmit()") == 1
    )  # Enter while the mic is live
    assert "SEND_COMMAND" not in voice_block  # no spoken send command


def test_the_page_may_use_the_microphone_but_not_the_camera() -> None:
    with TestClient(app) as client:
        policy = client.get("/", headers=BROWSER).headers["Permissions-Policy"]
    assert "microphone=(self)" in policy and "camera=()" in policy


def test_echo_the_listener_takes_notes_and_hands_them_to_the_postman() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    assert (
        'id: "listener", kind: "listener", name: "Echo", role: "News reporter"'
        in family
    )
    # Echo stands between the traffic cop and Percy: he listens, Percy carries.
    assert (
        family.index('id: "cop"')
        < family.index('id: "listener"')
        < family.index('id: "postman"')
    )
    assert (
        'kind === "listener"' in SCRIPT
    )  # his own cartoon (headphones, notepad)
    voice_block = SCRIPT.split("// ---- Voice input", 1)[1].split(
        "// The chat lives", 1
    )[0]
    for state in ('"listening")', '"noting")', '"noted")', '"handed")'):
        assert state in voice_block
    assert "Percy the postman" in voice_block
    # His bubbles are not part of the conversation saved as a PDF.
    assert '!message.classList.contains("listener-message")' in SCRIPT


def test_without_mic_permission_mic_is_disabled_and_echo_explains() -> None:
    voice_block = SCRIPT.split("// ---- Voice input", 1)[1].split(
        "// The chat lives", 1
    )[0]
    assert 'navigator.permissions.query({ name: "microphone" })' in voice_block
    assert 'setMicBlocked(status.state === "denied")' in voice_block
    assert 'event.error === "not-allowed"' in voice_block
    assert (
        "setMicBlocked(true);\n      echoCantHear(event.error);" in voice_block
    )
    assert "I can't hear you" in voice_block and "permission" in voice_block
    assert "voice.blocked) return" in voice_block  # never starts while blocked
    assert (
        ".chat-mic.is-blocked" in STYLES
        and ".listener-message.is-deaf .listener-muted" in STYLES
    )


def test_echo_snaps_a_photo_then_writes_while_the_visitor_speaks() -> None:
    voice_block = SCRIPT.split("// ---- Voice input", 1)[1].split(
        "// The chat lives", 1
    )[0]
    # A cartoon camera flash on arrival; the visitor's own camera is never
    # touched.
    assert (
        "if (!retry) echoSnaps();" in voice_block
        and 'playSfx("shutter")' in voice_block
    )
    assert "getUserMedia" not in SCRIPT and "camera=()" in Path(
        ROOT / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert (
        '"reporter-camera"' in SCRIPT
        and ".listener-message.is-snapping .camera-flash" in STYLES
    )
    # Writing starts as soon as speech is heard.
    assert (
        "recognition.onspeechstart" in voice_block
        and 'echoSays("Taking it down…", "noting")' in voice_block
    )
    assert ".listener-message.is-noting .listener-pencil" in STYLES


def test_zoom_in_and_out_for_the_page_and_the_chat_text() -> None:
    controls = re.findall(
        r'<(?:div|span) class="zoom-control[^"]*"[^>]*data-zoom-scope="(\w+)"',
        HTML,
    )
    assert controls == ["page", "chat"]
    for action in ("out", "reset", "in"):
        assert HTML.count(f'data-zoom="{action}"') == 2
    # The page zooms below the header (so the controls stay put); the chat
    # zooms its text.
    assert "main, .site-footer { zoom: var(--page-zoom, 1); }" in STYLES
    assert "#chat-messages { zoom: var(--chat-zoom, 1); }" in STYLES
    assert "const ZOOM_LEVELS = [0.8, 0.9, 1, 1.1, 1.25, 1.4, 1.6];" in SCRIPT
    assert "localStorage.setItem(`zoom.${scope}`" in SCRIPT


def test_max_and_mini_act_out_every_zoom_click_and_join_the_family() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    assert (
        'id: "zoomer", kind: "zoomer", name: "Max", role: "Zoom-in agent"'
        in family
    )
    assert (
        'id: "shrinker", kind: "shrinker", name: "Mini", role: "Zoom-out '
        'agent"' in family
    )
    assert (
        'kind === "zoomer"' in SCRIPT and '"zoomer-glass"' in SCRIPT
    )  # magnifying glass
    assert (
        'kind === "shrinker"' in SCRIPT and '"shrinker-beam"' in SCRIPT
    )  # shrink light
    zoom_block = SCRIPT.split("// ---- Zoom:", 1)[1].split(
        "// The chat lives", 1
    )[0]
    assert "zoomCameo(action, button, level, scope);" in zoom_block
    assert 'const kind = zoomingIn ? "zoomer" : "shrinker";' in zoom_block
    assert ".zoom-cameo-zoomer .zoomer-glass { animation: glass-zoom" in STYLES
    assert (
        ".zoom-cameo-shrinker .shrinker-beam { animation: beam-fire" in STYLES
    )


def test_stella_restyles_every_area_and_joins_the_family() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    assert (
        'id: "stylist", kind: "stylist", name: "Stella", role: "Font stylist"'
        in family
    )
    assert 'kind === "stylist"' in SCRIPT and '"stylist-glyph"' in SCRIPT
    # Header Aa panel (page size + font styles) and the chat's own Aa.
    assert 'id="text-settings-toggle"' in HTML and "data-font-choices" in HTML
    assert "data-font-cycle" in HTML.split('data-zoom-scope="chat"', 1)[1]
    for style in ("classic", "readable", "friendly", "typewriter"):
        assert f'html[data-font="{style}"] {{ --sans:' in STYLES
    font_block = SCRIPT.split("// ---- Font styles:", 1)[1].split(
        "// The chat lives", 1
    )[0]
    assert 'agentCameo("stylist", line, button, "restyle");' in font_block
    assert 'localStorage.setItem("font.style", id)' in font_block
    # The other pages pick the choice up too, before they draw.
    prefs = (ROOT / "static" / "text-prefs.js").read_text(encoding="utf-8")
    assert 'localStorage.getItem("font.style")' in prefs
    for page in ("privacy.html", "viewer.html", "updating.html"):
        assert '<script src="/static/text-prefs.js"></script>' in (
            ROOT / "templates" / page
        ).read_text(encoding="utf-8")
    for css in ("admin.css", "viewer.css"):
        assert 'html[data-font="classic"] body' in (
            ROOT / "static" / css
        ).read_text(encoding="utf-8")


def test_enter_sends_while_the_microphone_is_live() -> None:
    voice_block = SCRIPT.split("// ---- Voice input", 1)[1].split(
        "// The chat lives", 1
    )[0]
    handler = voice_block.split('document.addEventListener("keydown"', 1)[
        1
    ].split("}, true);", 1)[0]
    assert (
        '!voice.listening || event.key !== "Enter" || event.isComposing'
        in handler
    )
    assert "target !== chatInput && target !== micButton" in handler
    assert (
        "event.preventDefault();" in handler
        and "chatForm.requestSubmit();" in handler
    )
    # After the pause Echo shows his note and waits for Enter or the Send
    # button.
    assert (
        "then press Enter or Send and I'll hand it to Percy the postman"
        in voice_block
    )


def test_tilly_the_visitor_counter_joins_the_family() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    assert (
        'id: "counter", kind: "counter", name: "Tilly", role: "Visitor '
        'counter"' in family
    )
    assert 'kind === "counter"' in SCRIPT and '"counter-clicker"' in SCRIPT
    assert 'const VISITORS_SINCE_LABEL = "12 Dec 2026";' in SCRIPT
    assert "I started tracking on ${VISITORS_SINCE_LABEL}" in SCRIPT
    assert (
        'fetch("/api/visitors"' in SCRIPT and "loadVisitorTally();" in SCRIPT
    )
    assert ".cartoon-counter .cartoon-shirt" in STYLES


def test_every_family_member_has_a_fair_salary() -> None:
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    pay = dict(re.findall(r'id: "([a-z-]+)".*?\n\s*pay: (\d+),', family))
    assert len(pay) == 17
    assert (
        pay["manager"] == "100" and pay["head"] == "0"
    )  # Priyojit pays everyone
    assert (
        max(int(value) for key, value in pay.items() if key != "manager") < 100
    )
    # The same role pays the same, whoever does it.
    assert (
        pay["brother"] == pay["sister"]
        and pay["feedback-he"] == pay["feedback-she"]
    )
    assert pay["zoomer"] == pay["shrinker"]
    assert "Paid ${member.pay}K tokens" in SCRIPT and "family-pay" in SCRIPT


def test_agent_awards_rotate_fairly_one_award_a_minute_from_10_pm_ist() -> (
    None
):
    from math import gcd

    awards = SCRIPT[
        SCRIPT.index("// ---- The Agent Awards") : SCRIPT.index(
            "// ---- Agent team scenes"
        )
    ]
    # Bonus grows with the award: 1K a day, 5K a week, 20K a month, 50K a
    # quarter, 100K a year.
    bonuses = dict(
        re.findall(
            r'id: "(day|week|month|quarter|year)".*?bonus: (\d+) }', awards
        )
    )
    assert bonuses == {
        "day": "1",
        "week": "5",
        "month": "20",
        "quarter": "50",
        "year": "100",
    }
    assert "const SHOW_START_MINUTE = 22 * 60;" in awards  # 10 PM IST
    # One award a minute: the show lasts as many minutes as tonight's awards.
    assert "SHOW_START_MINUTE + tonightsPeriods(clock).length" in awards
    for label in ("day", "week", "month", "quarter", "year"):
        assert f'"Employee of the {label}"' in awards
    # Fair rotation through the 15 agents: Priyojit and the manager (who
    # presents) never win.
    assert 'member.id !== "head" && member.id !== "manager"' in awards
    stride = int(re.search(r"const AWARD_STRIDE = (\d+);", awards).group(1))
    assert gcd(stride, 15) == 1  # every agent gets a turn in each cycle
    # The Admin agent's lines: the advert, today's awards, and the missed show.
    assert (
        "Priyojit sir has helped us organise this, so we are doing it."
        in awards
    )
    assert "Today's awards: ${list}." in awards
    assert (
        "Sorry, you missed today's awards. Please do visit tomorrow at 10 "
        "PM IST!" in awards
    )
    assert 'doorSays(ADMIN_MISSED_LINE, "manager")' in awards
    # Winners get the bonus on their pay line and a badge on their card.
    assert "award bonus" in SCRIPT and "family-award" in SCRIPT
    assert "innerHTML" not in awards


def test_awards_markup_and_mobile_styles() -> None:
    page = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    for anchor in (
        'id="awards-sign"',
        'id="agent-awards"',
        'id="awards-board"',
        'id="awards-show"',
        'id="show-caption"',
    ):
        assert anchor in page
    assert (
        'role="status" aria-live="polite"'
        in page[page.index('id="awards-show"') :]
    )
    assert (
        ".awards-board { display: grid; grid-template-columns: "
        "repeat(auto-fill, minmax(min(100%, 220px), 1fr));" in STYLES
    )
    assert (
        "@media (prefers-reduced-motion: reduce)"
        in STYLES[STYLES.index(".awards-sign {") :]
    )


def test_the_awards_board_shows_only_tonights_awards() -> None:
    awards = SCRIPT[
        SCRIPT.index("function currentAwards(") : SCRIPT.index(
            "function awardsHeldBy("
        )
    ]
    # Only tonight's periods (the day, plus week on Sunday, month, quarter,
    # year at their ends).
    assert "const order = tonightsPeriods(clock);" in awards
    assert "given: clock.minute >= SHOW_START_MINUTE + minute" in awards
    # A winner is revealed only once given; until then a mystery card.
    assert "Winner revealed tonight at" in SCRIPT
    assert "award.given && award.winner.id === memberId" in SCRIPT


def test_festivals_world_days_and_family_days_are_wished() -> None:
    days = SCRIPT[
        SCRIPT.index("// ---- Special days:") : SCRIPT.index(
            "const celebrationBanner"
        )
    ]
    for wish in (
        '"Happy New Year"',
        '"Merry Christmas"',
        '"Happy Diwali"',
        '"Happy Holi"',
        '"Eid al-Fitr Mubarak"',
        '"Happy Lunar New Year"',
        '"Happy Hanukkah"',
        '"Happy Durga Puja and Dussehra"',
        '"Happy Easter"',
        '"Happy International Women\'s Day"',
        '"Happy Indian Independence Day"',
        '"Happy Engineers\' Day"',
        '"Happy Teachers\' Day"',
        '"Happy Programmers\' Day"',
        '"Happy Friendship Day"',
        '"Happy Raksha Bandhan"',
        '"Happy Ganesh Chaturthi"',
        '"Happy Vasant Panchami and Saraswati Puja"',
        '"Happy Chhath Puja"',
        '"Eid al-Adha Mubarak"',
    ):
        assert wish in days
    # The moon festivals have a date in each year of the checked table.
    for year in range(2027, 2031):
        for wish in ("Happy Holi", "Eid al-Fitr Mubarak", "Happy Diwali"):
            pattern = rf'"{year}-\d+-\d+": \["[^"]+", "{wish}"\]'
            assert re.search(pattern, days), (year, wish)
    assert "Happy New Year ${clock.year}" in days
    assert "to everyone around the world!" in days
    # Priyojit's family days: his parents', his wife's and his own birthdays,
    # and the wedding anniversary.
    for key, wish in (
        ('"2-17"', "Happy birthday to Priyojit sir's father!"),
        ('"3-2"', "Happy birthday, Priyojit sir!"),
        ('"3-26"', "Happy birthday to Priyojit sir's mother!"),
        ('"4-9"', "Happy birthday to Priyojit sir's wife!"),
        ('"4-21"', "Happy wedding anniversary, Priyojit sir and ma'am!"),
    ):
        family = days[days.index("const FAMILY_DAYS") :]
        assert f"{key}: [" in family and wish in family, key
    # The midnight IST change is noticed while the page is open, with confetti
    # once a day.
    assert "syncSpecialDay(); // midnight IST" in SCRIPT
    assert 'doorSays(day.line, "manager")' in SCRIPT
    assert (
        'id="celebration-banner"' in HTML and 'id="celebration-close"' in HTML
    )
    assert (
        ".celebration-banner[hidden]" in STYLES
        or ".celebration-banner" in STYLES
    )
    assert "innerHTML" not in days


def test_the_door_never_says_they_are_working_while_the_team_is_asleep() -> (
    None
):
    door = SCRIPT[
        SCRIPT.index("function syncAgentDoor(") : SCRIPT.index(
            "// ---- The Agent Awards"
        )
    ]
    # A knock with the chat open: Bruno while asleep, the working peep only
    # when awake.
    assert (
        "else if (teamAsleep()) doorAsleep();\n    else peepAndGuard();"
        in door
    )
    assert "they're tired and fast asleep" in door
    # Falling asleep cancels a working peep still on screen and fixes the
    # label.
    assert (
        "settleDoorAsleep();"
        in SCRIPT[SCRIPT.index("function setChatbotAvailable(") :]
    )
    assert "the team is asleep until" in door


def test_session_chip_says_agents_sleeping_when_calls_are_spent() -> None:
    asleep = SCRIPT[
        SCRIPT.index("function setChatbotAvailable(") : SCRIPT.index(
            "const chatState = {"
        )
    ]
    assert 'setAll("[data-session-usage]", "Agents sleeping");' in asleep
    assert 'setAll("[data-session-usage-short]", "Agents sleeping");' in asleep
    assert "chatState.limit = 0;" in asleep  # never "0/10" while asleep
    # At 5:30 AM IST an open page reloads itself: the agents wake with 0/10.
    assert "scheduleWakeUp();" in asleep
    wake = SCRIPT[
        SCRIPT.index("function scheduleWakeUp(") : SCRIPT.index(
            "function setChatbotAvailable("
        )
    ]
    assert "if (status.chatbot_available) window.location.reload();" in wake
    assert "else scheduleWakeUp(60000);" in wake
