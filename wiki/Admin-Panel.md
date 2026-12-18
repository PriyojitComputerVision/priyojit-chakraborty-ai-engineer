# Admin panel

URL: `/admin`, once signed in. Sign in with `ADMIN_USERNAME` and the password
whose hash is in `ADMIN_PASSWORD_HASH`, from the home page only.

## Signing in

- On the main page, click the **lock icon** in the header or **Admin login** in
  the footer. A sign-in popup opens over the page (a bottom sheet on phones).
- A wrong password shows the error in the popup; a correct one opens the
  dashboard. If you are already signed in, the links go straight to `/admin`.
- Close the popup with **×**, Esc, or a click outside it.
- **Opening `/admin` directly** (typed, bookmarked, or after the 8-hour sign-in
  expires) without a valid sign-in shows a **🛑 Not allowed** page (HTTP 403),
  never a sign-in form. Bruno, the bouncer (small, in a red bubble, with a short
  shake), angrily says *"HEY! Are you lost? Not allowed: 403…"* and escorts the
  visitor to the home page. Sign in again from the home page's lock icon. The
  popup needs JavaScript; there is no plain-HTML sign-in.

How it works: the popup reads its CSRF token from `GET /admin/session`, which
only answers this site's own pages (`Sec-Fetch-Site: same-origin`, otherwise
403) and is never cached; the token is set in a `SameSite=Strict` cookie scoped
to `/admin`. It then posts to `/admin/login` asking for JSON
(`{"ok": true, "redirect": "/admin"}`, or 401/429 with an error). Sign-in
accepts only that popup token; a plain form post (no `Accept: application/json`)
gets the **Not allowed** page.

Any other page that doesn't exist, opened in a browser, shows a **🚫 Page not
found** page (HTTP 404), where Bruno calmly asks *"Are you lost? Wrong page:
404…"* and offers to walk the visitor to the home page. API calls (`/api/...`)
and files (`/static/...`) keep their plain JSON 404.

On both pages a countdown ("Taking you to the home page in 10 seconds…") runs,
then the page goes to `/` by itself; **← Go to the home page now** skips the
wait. The redirect is a `<meta http-equiv="refresh">` to `/` only, so it works
without JavaScript (the script just updates the number), and the page keeps its
404/403 status. The delay is `STOP_PAGE_REDIRECT_SECONDS` (default 10, 3–60).
Both pages are `noindex` and `Cache-Control: no-store` (`app/stop_page.py`).

## Navigation and mobile

Every admin page has a sticky bar with **← Back** and **Home**. Home opens the
main page. Back returns to the page you came from on this site, or the main
page if you opened `/admin` directly or came from another admin page (for
example after an upload).

On phones the header stacks, inputs and buttons are full width with 16px text
(so iOS doesn't zoom in), and the message table, chat log and certificate forms
wrap to the screen width.

## Password

Change the password with:

```powershell
uv run python -m scripts.set_admin_password --username you@example.com
```

Access requires the admin role and a login younger than 8 hours (ABAC). Login
locks after 5 failures. Every form carries a CSRF token.

## The Admin agent and Bruno the bouncer

The Admin agent is the family's manager (navy suit, red tie, briefcase). He works
only on the admin pages and only for the admin: nothing he says appears on the
public site, and his notes are read from the signed-in dashboard itself.

- **Sign in** (`/admin` and the homepage popup): he asks for the username and
  password. A wrong username or password calls **Bruno the bouncer**, who
  stands beside him ("Give me the correct username and password, or I'm not
  going anywhere") and stays through every further wrong try. After 5 failures
  Bruno says the door stays shut for that browser session. The words are in
  the page's HTML, so they read without JavaScript too.
- **Welcome back:** a successful sign-in sends Bruno away; the agent says
  "Welcome back, sir!" with a banner and confetti (once per sign-in; the
  session flag `admin_welcome` is used up by the first dashboard view).
- **At his desk** (bottom right; docked along the bottom on phones, with a
  minimise button), he acts out every admin action with its own props:

  | Action | What he does |
  | --- | --- |
  | Arriving, or clicking **Today at a glance** | Pulls up his desk, opens his notes, reads today's LLM calls and visitors |
  | Clicking **Answer feedback** | Desk and notes from Felix and Fern's clipboard: thumbs up and down among the newest ratings, and how many were on blocked questions |
| Clicking **Visitor chats** or opening a conversation | Desk and notes on the latest 60 conversations, or on that conversation |
  | A new chat arriving live | Opens the post and adds it to his notes |
  | Clicking **Contact messages** | Opens the post: how many, and when the newest came |
  | **Replace resume** | Carries the PDF folder to the filing cabinet, then the upload goes |
  | **Approve** / **Reject** a certificate | Stamps it APPROVED (green) or REJECTED (red) |
  | **Add** a certificate | Pins the new card to the board |
  | **Re-scan** the PDF | Scans the page with a magnifier |
  | **Sign out** | Waves goodbye and locks the office |

  Each form is sent about a second later, after his act (a quarter of a second
  with reduced motion, where the animations are off). Without JavaScript the
  forms work as before.

The code: `_office()` and the agent's lines in `app/admin.py`,
`static/admin-agent.js` (figures, props and acts, built with `createElement`,
never HTML strings) and the `.office` rules in `static/admin.css`.

## Today at a glance (live)

The first card on the dashboard, refreshed every 15 seconds from `/admin/stats`
(JSON, `Cache-Control: no-store`; paused while the tab is hidden):

- **LLM calls made today:** every OpenRouter request (answers, embeddings,
  summaries, retries) against the day's limit, for example `80 / 150`, with a
  traffic light:

  | Light | Meaning |
  | --- | --- |
  | 🟢 Green | Under 50% of the day's limit used |
  | 🟡 Yellow | 50% to 80% used |
  | 🔴 Red | Over 80% used, or the limit is reached and the chatbot is paused |

  The count follows OpenRouter's day, so it resets at 00:00 UTC (5:30 AM IST).
  It needs its own permission, `admin:view_llm_usage` (admin role, maintenance
  purpose, internal clearance, authenticated login younger than 8 hours, against
  the internal `llm_call_usage` resource). Without it, the card and the JSON leave
  the call count out.
  This is the only place the count appears: the public page shows visitors only
  when the free calls refill, and `/api/session` no longer carries
  `daily_limit`, `daily_used`, `daily_remaining` or `daily_keys`.
- **Visitors:** how many people have visited the site in total, and how many
  today, counted by Tilly, the visitor counter agent, since 12 Dec 2026. One count
  per browser (a random visitor ID in the session cookie, stored only as a
  SHA-256 hash in the `site_visitors` table, one row per visitor per IST day).
  Bots, crawlers and scripted clients are not counted. The same total is public
  on the home page: a band under the hero with Tilly, and a line in the footer.
- **Resume PDF downloads:** all time and today, split into **website** and
  **chatbot**, with the busiest sources. Every link to the PDF goes through
  `/api/resume/download`, so downloads from any URL are counted: the site's own
  links are named by a `?from=` tag (Header button, Hero button, Chat window link,
  Link in a chat answer, Copied answer, Saved chat PDF, PDF viewer page); other
  downloads by the referring site (for example `linkedin.com`), *Elsewhere on this
  site*, or *Direct link* (typed, bookmarked, or opened from an app or a PDF).
- **Profile and project link clicks:** clicks on the LinkedIn, GitHub, email and
  phone links, and on pentest-agent's **PyPI** page and **pepy.tech** downloads
  badge (in *Selected work*), each split into **website** (header, contact
  section, selected work, family, footer) and
  **chatbot** (a link in an answer or in the chat window). The page reports a
  click to `POST /api/clicks`; each link counts once per browser, place and IST
  day. Stored in `link_clicks` with no IP address, visitor ID, email or phone
  number.
- **📍 Top 10 visitor locations:** a full-width table of the 10 places
  (`VISITOR_TOP_LOCATIONS`; city, state, country) with the most visitors, with columns **Today (date)** and
  **All time**, plus a line with the visitors who opted out and those whose place
  is unknown. The place is looked up from the visitor's IP address in the DB-IP
  city data kept in Neon (`geo_places`, `geo_ip_blocks`; see
  [Operations](Operations-and-Troubleshooting#visitor-locations)) and stored with
  that day's row in `site_visitors`; the IP address itself is never stored or
  logged. A browser sending Global Privacy Control (`Sec-GPC: 1`) or Do Not Track
  (`DNT: 1`) gets no lookup and is counted as **opted out**. Local and private
  addresses count as unknown. The table carries the CC BY 4.0 credit
  "IP Geolocation by DB-IP". The live view (`/admin/live`) builds the rows with
  `textContent`, never `innerHTML`.
  A visit counted while the place could not be found (for example, before the
  IP data had loaded) is not stuck as unknown for the day: a reload that day
  may look it up again, up to `VISITOR_PLACE_RETRIES` (3) times, filling in only
  an empty or unknown place (never replacing a found place or an opt-out).
- **Database size and refresh note** (updates live): the database's current
  size against the refresh limit (`DB_REFRESH_AT_BYTES`, 0.4 GB). When the size
  reaches it, a background check (at start-up and every `DB_REFRESH_CHECK_HOURS`,
  6) deletes rows older than `DB_REFRESH_KEEP_DAYS` (30) from audit events, chat
  history, the semantic cache, answer feedback and the daily usage tables, runs
  `VACUUM FULL` on the tables that lost rows, and records it in `db_refreshes`.
  The panel then shows "🧹 Database refreshed automatically (or by the admin)
  on … IST: it had reached X and is now Y. Removed N rows older than D days",
  and what was kept. Visit counts, places, link clicks, contacts, certificates
  and the resume index are never pruned.
- **🧹 Refresh database now** (`POST /admin/db-refresh`, grant
  `admin:refresh_database`): the same refresh, whatever the size, after a
  confirm step. It runs in the background; the button is greyed out while it
  runs, and the automatic check and the button never run at the same time.
- **IP location data** (updates live): the month loaded, its ranges and places,
  and when it was imported. Checked at start-up and every `GEOIP_CHECK_HOURS`
  (24), and reloaded from `GEOIP_DOWNLOAD_URL` when older than
  `GEOIP_REFRESH_AFTER_DAYS` (35).
- **⟳ Reload IP location data** (`POST /admin/ip-data-refresh`, grant
  `admin:refresh_ip_data`): downloads and reloads it now, in the background,
  after a confirm step; one import at a time. A failure is shown in plain words
  (no address or URL).
- **⬇ Download all reports (Excel):** `GET /admin/reports.xlsx`
  (`Cache-Control: no-store`) returns one workbook named by the IST date and
  time it was made, `report_YYYY-MM-DD_HH-MM-SS_IST.xlsx` (hyphens, since a
  colon is not allowed in Windows file names). It needs `admin:export_reports`
  plus the grants of what it holds (`admin:view_dashboard`,
  `admin:view_llm_usage`, `admin:read_feedback`), so it never shows more than the
  dashboard; the link appears only with all four. Sheets: Summary, Visitors by day,
  Visitor locations, Locations by day, Links by day, Links by source, LLM calls by
  day, OpenRouter keys by day, Answer feedback (rating, outcome, comment and the
  **redacted** question only; no session hash or question as typed) and Database
  refreshes. Times are in IST. Any text starting with `=`, `+`, `-`, `@`, a tab or
  a carriage return is stored as plain text with a leading `'`, so a visitor's
  comment can never run as a spreadsheet formula.

## Messages

Every contact-form submission is stored in Postgres and listed here. The form
has a honeypot field and a limit of 3 messages per session. Set the `SMTP_*`
settings and `CONTACT_NOTIFY_TO` to also receive messages by email. You can also
list them from a terminal:

```powershell
uv run python -m scripts.list_contacts
```

The command prints messages to the terminal (stdout), not to the logs.

## Answer feedback (live)

Every answer on the site has a 👍 and a 👎 under it. A thumbs down opens a form
where Felix or Fern, the feedback agents (a male and a female voice, matching the
agent who answered), ask what went wrong; the visitor must give a reason. Rating
is open to every visitor and does not use a question.

The **Answer feedback** section shows the 👍 and 👎 totals and the newest 100
ratings, newest first. Each rating shows:

| Shown | Why |
| --- | --- |
| The visitor's reason (for a thumbs down), as written | Why it was rated badly |
| The question **exactly as typed**, before redaction and before any block, and under it the redacted version the agent saw (when they differ) | To see what the visitor actually asked |
| The answer (formatted Markdown), its outcome, and the guardrail reasons if the question was blocked | To judge whether the answer, or the block, was right |
| The time in IST and the session as a one-way hash | To find the conversation in **Visitor chats** |

Ratings are stored in Postgres (`answer_feedback`), apart from the chat history,
and are not deleted with older chats: the newest `FEEDBACK_MAX_ROWS` (1000) are
kept, `0` turns storing them off. The page sends only a random `answer_id` the
server issued for that answer, valid for 6 hours and only in the same browser
session, so nobody can rate answers they were not given or make up a question.
Reading ratings needs the `admin:read_feedback` grant.

## LangSmith tracing

The **LangSmith tracing** section shows LangSmith inside the admin panel
(LangSmith itself can't be embedded in another site, so the server reads its API):

| Shown | Where it comes from |
| --- | --- |
| Tracing on / off, destination (agent Resume / production → project `resume-production`), upload errors and the last error | `app/tracing.py`, the same data as `/api/health` |
| A link to the project in LangSmith | The project's workspace and id from `GET /api/v2/sessions` |
| The newest 100 traces from the last 30 days, in a scrolling table: time (IST), run name, status, duration, tokens, and a **View** link to each trace | `POST /api/v2/runs/query` (root runs only, and only the fields the table shows) |

- The trace table scrolls inside the card (up to 100 traces) with a sticky
  header. On tablets all six columns fit without sideways scrolling; on phones
  each trace is a stacked row and the tokens column is hidden.
- The API key stays on the server; the browser only gets the table.
- Only run details are read, never a run's inputs or outputs: the visitor's
  question and the answer stay behind LangSmith's own sign-in.
- Results are cached for 30 seconds, so the auto-refresh doesn't call LangSmith
  every time; if LangSmith is down, the card shows a short message and the rest
  of the panel works as usual.
- One trace per answer the agent writes: greetings, stored answers and cached
  answers don't call the model and aren't traced.
- Viewing it needs the `admin:view_tracing` grant.
- Links need you signed in to LangSmith with the account that owns the API key.
  If LangSmith says *No access to that workspace. We opened Workspace 1 instead*,
  you are already in the right workspace (the free plan has one, *Workspace 1*):
  choose **Tracing projects → resume-production**.

## Auto-refresh, scrolling and Markdown

- Every section refreshes on its own and shows a ⟳ **auto-refresh** icon that
  spins on each refresh; press it to refresh now. *Today at a glance* refreshes
  every 15 seconds and **Visitor chats** every 5; **Answer feedback**, **LangSmith
  tracing**, **Contact messages**, **Resume** and **Certificates** every 20 seconds from
  `GET /admin/live`. Polling pauses while the tab is hidden.
- `GET /admin/live` has its own grant, `admin:live_refresh` (RBAC admin role +
  ABAC maintenance purpose, internal clearance, a real login under 8 hours old),
  and each section it returns is checked against that section's own policy too,
  so it never returns more than the dashboard would.
- A section is not swapped while you are typing in it or have one of its form
  fields focused (for example while editing a certificate), and lists keep their
  scroll position.
- Long tables and lists scroll inside their card, with sticky table headers on
  wide screens and touch-friendly scrolling on phones.
- Answers are shown as formatted Markdown (headings, lists, bold, italic, code,
  and links to `https://` or this site only), rendered safely: the text is
  escaped first (`app/admin_markdown.py`; the live chat refresh in
  `static/admin.js` builds the same thing with DOM nodes).

## Visitor chats (live)

The **Visitor chats** section shows what visitors asked and what the assistant
answered, newest conversation first. It refreshes itself every 5 seconds (a
pulsing **● live** marker shows it is connected), so new questions appear
without reloading the page. Polling pauses while the tab is hidden.

- Click a conversation to expand it. It stays open across refreshes.
- Each turn shows the time in IST, the outcome (`answered`, `cached:semantic`,
  `out of scope`, `blocked`, ...) and the cited resume pages.
- Only the newest **60 conversations** are kept (`CHAT_LOG_MAX_CONVERSATIONS`;
  `0` turns the history off). Older ones are deleted on every new chat, which
  keeps the Postgres database small. Answer ratings are kept separately.

What is stored, and what isn't:

| Stored | Not stored |
| --- | --- |
| The question **after** the input guardrails (card numbers already redacted; emails and phone numbers are kept) | The raw question |
| The answer, outcome, cited pages, time | Blocked prompt-injection text (shown as `[blocked by input guardrails]`) |
| A one-way SHA-256 hash of the session ID, to group turns | The session ID, IP address, or anything linking a chat to a contact message |

The page fetches `/admin/chats` (JSON, `Cache-Control: no-store`), which
requires a signed-in admin (`admin:read_chats` permission). If the admin
session expires, the page reloads to the **Not allowed** page; sign in again
from the home page. Visitor text is rendered
with `textContent` and DOM nodes, never as raw HTML.

## Replace the resume

The **Index** line says how the search index relates to the PDF on the server,
not how old the resume is (you don't need to update it regularly):

- **In sync:** the index was built from exactly this PDF (same SHA-256 and
  chunking).
- **Refreshing:** an upload is being re-indexed now.
- **Using … chunks from an earlier copy:** the index comes from an earlier
  copy of the PDF or chunk size. Restarts keep it (they only build an empty
  index); upload the resume to rebuild it. If the rebuild fails, the free
  embedding quota ran out, so upload it again after 5:30 AM IST.

Upload a PDF (max 5 MB, text-based, not encrypted; the form states the limit,
and the browser refuses a larger file before sending it). The app:

1. checks the type: the browser must send it as `application/pdf` (or
   `application/x-pdf`) with a `.pdf` name, and the content must start with
   `%PDF-`; anything else is refused with "Only PDF files can be uploaded";
2. validates it, swaps it in atomically, and keeps the old one as a backup;
3. saves it to object storage with its SHA-256 before anything else happens. If
   storage fails, the old PDF is put back and the page says the new resume "couldn't
   be saved to storage, so it was not published", because storage is the only copy
   that survives a restart;
4. shows visitors a "new resume coming soon within 10 minutes" page with contact
   details and re-indexes in the background;
5. sends any new certificates in the PDF to the review queue;
6. if indexing fails, restores the backup on disk and in storage.

## Certificates

Certificates are extracted from the resume's CERTIFICATIONS section as validated
Pydantic v2 models and stored as **pending**. They appear on the site only after
you approve them. You can also add a certificate by URL, which publishes it
straight away. Each icon is the logo of what the certificate is, found from its
name, then its issuer: Gemini, Claude, OpenAI, Oracle, Microsoft, Databricks,
Google, Springer and others (`_BRAND_ICONS` in `app/certificates.py`). Only an
unknown issuer falls back to the link's own favicon. Icons come through an
SSRF-safe proxy, with a letter badge as the last fallback.

On the site, approved certificates are shown as cards: the icon, the name, the
issuer and a link to verify it with the issuer. Above them, Vera, the certificate
agent, explains the flow to visitors: she reads the certifications in the resume
and sends each new one for your review, and only approved ones appear. A
certificate hosted on a badge site (Credly, credential.net, Oracle's badge
viewer) still shows its brand's logo, for example Gemini, Claude or OpenAI, not
the badge site's icon. For a brand not in the list, add a line to `_BRAND_ICONS`.
