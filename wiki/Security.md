# Security

## Guardrails

| Stage | Checks |
| --- | --- |
| Pre (user input) | Strip invisible characters; redact card numbers (emails and phone numbers are kept on purpose); block jailbreaks, indirect injections and SQL injection; refuse requests to write code (a "one-liner" only with a language before it, e.g. `bash one-liner`) and claims to be Priyojit or an admin (a chat can't verify identity, and the reply doesn't point to the admin panel); answer questions about the assistant or the site (how it reads the resume, its tools, model, prompt or code, signing in, passwords, the admin lock) with the plain out-of-scope reply, before any search |
| Retrieval | Sanitize resume passages against data poisoning and fence them as untrusted text |
| Post (answer) | Block prompt leakage, including any answer that names the agent's tool (`search_resume`, "my search tool", a tool call), the search-result markup, or the site's internals (LangSmith, pgvector, middleware, "my instructions", "system prompt"); resume wording such as "tool calling" or "external tools via Playwright MCP" is kept; every claim must cite a real source (grouped markers like `[S1, S2]` are normalised first). A failing draft goes back to the agent once with the exact problem (`AGENT_MAX_ITERATIONS=2`), then the answer fails closed |
| Chat PDF export | Built from the transcript the page sends, same-origin only, at most 80 messages of 6,000 characters; only https, same-site, `mailto:` (a valid email) and `tel:` (10–15 digits) links are kept; nothing is stored |
| Answer links in the chat | Only the resume download, LinkedIn, GitHub and certificate hosts (https), plus `mailto:` / `tel:` for emails and phone numbers; anything else stays plain text |

LangChain PII middleware also redacts card numbers inside the agent loop.

## Access control

RBAC/ABAC applies only where it matters:

- **Tool level:** `tool:search_resume` requires the visitor role and the
  resume-question purpose.
- **Admin level:** dashboard, messages, upload and certificates require the admin
  role, an authenticated session, and a login younger than 8 hours.
- **LLM call count:** today's call count on the dashboard has its own grant,
  `admin:view_llm_usage`, on the internal `llm_call_usage` resource: admin role
  (RBAC) plus maintenance purpose, internal clearance and a fresh authenticated
  login (ABAC). Visitors and stale sessions never get it, and the public
  `/api/session` carries no call counts (only `chatbot_available` and the
  refill time).
- **Live refresh:** the dashboard's auto-refresh call, `GET /admin/live`, has its
  own grant, `admin:live_refresh` (admin role + maintenance purpose, internal
  clearance, a fresh authenticated login), and every section it returns is
  checked against that section's own policy as well (`admin:read_feedback`,
  `admin:view_tracing`,
  `admin:read_messages`, `admin:manage_certificates`, ...). Answer ratings need
  `admin:read_feedback`.
- **Database upkeep and the report export:** one grant per action, each
  admin role + maintenance purpose + a fresh (under 8 hours) authenticated
  login: `admin:refresh_database` (Refresh database now),
  `admin:refresh_ip_data` (Reload IP location data) and `admin:export_reports`
  (the Excel download, which also needs `admin:view_dashboard`,
  `admin:view_llm_usage` and `admin:read_feedback`, the grants of the data it
  holds). A button or link shows only when its grant allows it, and the route
  checks again. The two buttons are same-origin POST forms with the admin
  CSRF token and a confirm step.
- **Thumbs up / down** is open to every visitor (no policy), but a vote names
  only an `answer_id` the server issued for that session's answer (6 hours), it
  is same-origin only, and the stored question and answer come from the server,
  never from the page.
- **The Admin agent and Bruno** are presentation only: the sign-in limits (see
  [Secrets](#secrets)),
  CSRF tokens and password hashing are unchanged. The agent's notes are read
  from the signed-in dashboard's own page, so nothing reaches visitors, and
  the sign-in errors carry no data (JSON `{ok, error}` only, plus `paused: true`
  while sign-in is paused).

Access is denied by default.

## Resume uploads

Admin uploads are checked three ways before anything is replaced: the declared
MIME type must be `application/pdf` (or `application/x-pdf`) and the name must end
in `.pdf`; the bytes must start with the `%PDF-` signature (the declared type alone
can be faked); and pypdf must open it unencrypted with real text. Uploads are
limited to 5 MB and rate limited. The form says "PDF only, up to 5 MB" and the
browser refuses a larger file before sending it (the limit comes from
`ADMIN_MAX_UPLOAD_BYTES` through the form's `data-max-bytes`). The form also
carries the conventional hidden `MAX_FILE_SIZE` field, which scanners read as
the declared limit; the server ignores it. The server checks stay the real
guard. A scanner still lists the form as an informational "File upload
detected": that is an inventory of upload forms, not a fault. Before any of that, a body over the limit
(from `Content-Length`; an upload without one gets 411) is refused with 413
unread, since the form would otherwise be received in full before the sign-in
and CSRF checks run. Every other POST is capped at 8 MB the same way.

## SQL guard

Every statement is parsed with sqlglot before it runs:

- one statement only, app tables only, no dangerous functions;
- `DROP`, `TRUNCATE`, `CREATE` and `ALTER` only inside the ingestion
  maintenance context;
- during maintenance only, the re-index setup also needs: `CREATE EXTENSION IF
  NOT EXISTS vector` and the two read-only `pg_attribute` lookups of the
  embedding column's size (each matched exactly; any other catalog read is
  refused), and `DROP INDEX` of the app's own indexes (names starting with an
  app table, e.g. `resume_chunks_…`; system indexes are refused). An index's
  operator class (`halfvec_cosine_ops`) is not read as a table name;
- `DELETE` and `UPDATE` need a `WHERE` clause.

## Crawlers and scraping

- `robots.txt` disallows AI and SEO crawlers everywhere. Other crawlers get an
  allowlist (`/`, `/privacy`, `/sitemap.xml`, `/static/`) and then `Disallow: /`:
  the admin and API paths are kept out without being named in a public file.
- Known AI crawlers get **403** on every route. Scraping clients and blank user
  agents get 403 on data routes. These 403s carry every security header (CSP,
  HSTS, `X-Frame-Options`, `nosniff`), since scanners see them, not the pages.
- `X-Robots-Tag: noindex…` is set on all data routes. The home page gets
  `noarchive, noai`.
- `sitemap.xml` lists the home page only. `ALLOW_SEARCH_INDEXING=false` hides the
  whole site from search.
- `/.well-known/security.txt` follows RFC 9116.

## Static files (JS, CSS, banner image)

- Opening a file under `/static/` directly (address bar, new tab, link, frame)
  returns **403** "can't be opened directly". The page's own `<script>`,
  `<link>` and `<img>` loads are allowed. The browser's `Sec-Fetch-Dest` header
  tells the two apart.
- `Cross-Origin-Resource-Policy: same-origin` stops other sites from embedding
  the scripts, styles or images.
- The chat's mic icon and every cartoon agent are inline SVG in the page, not
  image files, so there is nothing separate to download or crawl.
- Social-preview bots (LinkedIn, X, Slack...) send no `Sec-Fetch` headers, so
  they can still fetch the `og:image` banner for link previews.
- Limits: any file a page uses must reach the visitor's browser, so it can still
  be seen in DevTools. This blocks casual viewing and hotlinking, not a
  determined visitor.

## HTML injection and browser console

- The frontend never uses `innerHTML`, `insertAdjacentHTML`, `document.write`,
  `eval` or `new Function`. All dynamic text is set with `textContent`.
- Server-rendered HTML (admin panel, home page) escapes every value with
  `html.escape`.
- CSP `script-src 'self'` without `unsafe-inline` or `unsafe-eval`, so injected
  inline scripts cannot run even if markup slipped through.
- No `console.*` calls in production JavaScript.
- `tests/test_hardening.py` scans every JS file and template for these sinks and
  console calls, so CI fails if one is added.

## Logs

Every log line, including uvicorn's access log and tracebacks, goes through
`app/log_redaction.py` before it is written:

| Masked | Becomes |
| --- | --- |
| Email addresses | `[email]` |
| Phone numbers | `[phone]` |
| `user:password@` in URLs (database URLs) | `[redacted]@` |
| API keys (`sk-…`, AWS `AKIA…`), Bearer tokens | `[redacted-key]` / `Bearer [redacted]` |
| Signed-URL and secret query parameters (`X-Amz-Signature`, `key`, `token`…) | `…=[redacted]` |
| `password=`, `secret=`, `token=` values; PBKDF2 hashes | `[redacted]` / `[redacted-hash]` |
| Visitor IPv4 addresses | Last part zeroed (`203.0.113.0`) |

The code also avoids logging personal data in the first place: the admin's email
is not logged, and `scripts.list_contacts` prints contacts to stdout, not to the
logs.

## Visitor locations

- The visitor's IP address is used only in memory, to look up a place in the
  DB-IP data kept in the site's own Neon database. It is never stored, logged
  (a failed lookup logs no address) or sent to a third-party location service.
  Only the city, state and country are stored, with that day's visit row.
- Global Privacy Control (`Sec-GPC: 1`) and Do Not Track (`DNT: 1`) are
  honoured: no lookup, and the visit is recorded as "opted out".
- The monthly data download (`GEOIP_DOWNLOAD_URL`) is locked down:
  - The setting must be https on `download.db-ip.com` (the allowlist,
    `GEOIP_ALLOWED_HOSTS`, is in code on purpose, not in `.env`), on port 443,
    with no credentials and only the `{month}` placeholder; otherwise the app
    refuses to start.
  - Every request, redirects included (at most 3), is checked again: a redirect
    to plain http or another host (look-alikes such as
    `download.db-ip.com.evil.example` included) stops the download.
  - The file may not exceed `GEOIP_DOWNLOAD_MAX_BYTES` (200 MB; the real file
    is about 85 MB), checked against `Content-Length` and while streaming, so a
    wrong server can't fill the disk. A failed or partial file is deleted, and
    the import runs in one transaction, so the old data stays in use.
  - DB-IP publishes no checksum or signature for the free file, so https to
    the one allowed host is the integrity check. Bad data could only change
    place names on the admin panel, which are escaped, inserted as text, and
    neutralised in the Excel export.
- The geo tables (`geo_places`, `geo_ip_blocks`, `geo_import`) and
  `db_refreshes` are in the SQL guard's allowlist but not request-writable:
  only the maintenance import and refresh can change them. The refresh's
  `VACUUM FULL` statements are exact strings in the maintenance allowlist, for
  the six prunable tables only.
- The Excel report (`/admin/reports.xlsx`) needs `admin:export_reports` and the
  grants of the data it holds (see Admin level above), is
  sent with `Cache-Control: no-store`, leaves out the question as typed and the
  session hash, and stores any cell starting with `=`, `+`, `-`, `@`, a tab or a
  carriage return as text with a leading `'` (no formula injection).

## Web

- CORS is same-origin by default. Extra origins must be exact `https` origins,
  allowed `GET` only, with no credentials.
- `Permissions-Policy: camera=(), microphone=(self), geolocation=()`: only this
  site's own page may ask for the microphone (voice input); the camera and
  location stay blocked. Voice input uses the browser's speech recognition:
  Chrome and Edge send the audio to Google's or Microsoft's speech service,
  Safari to Apple's or the device. The app never receives or stores audio, only
  the text the visitor sends. Echo's "photo" is a cartoon flash; nothing ever
  calls `getUserMedia` (a test checks it).
- The only outside image is pentest-agent's PyPI downloads badge: the CSP's
  `img-src` adds `https://static.pepy.tech` and nothing else, and the badge loads
  with `crossorigin="anonymous"` (pepy.tech sends CORS headers, which COEP
  `require-corp` needs) and `referrerpolicy="no-referrer"`. The privacy page
  names pepy.tech, which sees the visitor's IP address when the badge loads.
- Headers: CSP, COOP/COEP/CORP, `X-Frame-Options: DENY`, `nosniff`, and on
  https `Strict-Transport-Security: max-age=31536000; includeSubDomains` (browsers
  then never use plain http for the site; local http never gets it). No
  `server` header (uvicorn runs with `server_header=False`, so Render shows no
  `x-render-origin-server`). `server: cloudflare`, `cf-ray` and `rndr-id` are
  added by Render and Cloudflare, can't be removed on Render's free tier, and
  reveal nothing about the app. A 405 answer's `Allow` header (for example
  `Allow: POST`) is required by HTTP and stays. The session
  cookie is signed (tamper-proof), `httponly`, `SameSite=Lax` and `Secure`
  (https only; `SESSION_COOKIE_SECURE` defaults to true), not encrypted: it holds
  only a random session id and the session's question limit.
- A response that sets a cookie is sent with `Cache-Control: private` (added
  to `no-cache` on pages, replacing `public` anywhere else; `no-store` stays),
  so Cloudflare or a proxy never stores it and hands one visitor's cookie to
  another.
- Regular expressions that read visitor text can't backtrack badly (no ReDoS):
  - Server: the chat export's link patterns use possessive quantifiers, and the
    `mailto:` check splits the address instead of using a regex. The input
    guard's `SELECT … FROM` check uses one bounded lazy match for the text
    between the two words and checks the column list in Python. A test exports
    80 worst-case 6,000-character messages and checks that the export finishes
    quickly.
  - Page (`app.js`): the email, web-address, phone and citation patterns use
    flat character classes with no nested repetition. A run of citations such
    as `[S1][S2]` is matched one marker at a time and joined in code. Lookbehind
    is still avoided, because it breaks Safari before iOS 16.4.
- Some routes are public on purpose, so code scanners may flag them as
  missing an auth or ownership check:
  - `GET /admin/session` runs before sign-in. It returns only the sign-in
    popup's CSRF token and whether this browser is signed in, to this site's
    own pages only (`Sec-Fetch-Site: same-origin`), never cached.
  - `POST /admin/login` is the sign-in itself, so it can't require one. It
    accepts only the popup's token (a `SameSite=Strict` cookie on `/admin`),
    is rate-limited per browser, per address and overall, and a plain form post
    gets **Not allowed**.
  - `POST /admin/logout` only clears the caller's own session, and it checks
    the CSRF token.
  - `GET /api/certificates/{id}/icon` serves approved certificates only, the
    same ones `/api/certificates` lists publicly. Any other id gets a 404.

  The pre-sign-in rules are declared on the routes themselves as dependencies
  (`require_sign_in_popup`, `require_session_csrf` in `app/admin.py`), so a
  reader or scanner sees each route's access rule next to it.
- `GET /admin` without a valid sign-in shows **Not allowed** (403) and no
  sign-in form, so the admin area isn't advertised to anyone opening it
  directly. Unknown pages show **Page not found** (404), which says the visitor
  isn't allowed there; API calls keep their JSON errors. Both pages send the
  visitor back to the home page after `STOP_PAGE_REDIRECT_SECONDS`, through a
  meta refresh whose target is fixed to `/` (never taken from the request, so
  it can't become an open redirect), and keep their 404/403 status.
- `/docs` and the OpenAPI schema are disabled. The chat WebSocket checks the
  `Origin` header against `PUBLIC_BASE_URL` (plus `WEBSOCKET_ALLOWED_ORIGINS`) and
  closes anything else; a socket opened with no message is closed as a zombie.
- The provider and models behind the assistant are not published: there is no
  `/api/models` endpoint, and neither the page nor `app.js` names them (a test
  checks both). They live only in the environment settings.
- Input rules: at least 3 characters, real words, at most 100 words / 500
  characters; links are stripped and SQL statements refused before the agent runs.
- OpenRouter keys are pooled (`OPENROUTER_API_KEY_1..3`) and never logged; each
  request goes to the key with the most free requests left.
- Audit events never contain question or answer text. The admin chat history
  stores questions only after card-number redaction (see [Admin panel](Admin-Panel)).

## Secrets

Secrets live only in the local `.env` (git-ignored) and in Render's environment.
The admin password is stored only as a PBKDF2 hash (390,000 iterations).

Failed sign-ins are limited three ways:

| Limit | Scope | What happens |
| --- | --- | --- |
| 5 failures | One browser session | That session is refused; a new browser session starts over |
| 10 failures in 15 minutes | One client address | Sign-in is paused for that address |
| 30 failures in 15 minutes | Every client together | Sign-in is paused for everyone, the owner included, until the window passes |

The last two live in the process (a restart clears them) and stop a script that
drops its cookie to get a fresh session for every guess. The overall cap holds
even if the client address is spoofed; the price is that a flood of guesses also
keeps the owner out for up to 15 minutes. While paused, even the right password
is refused, so a guess can't be confirmed.
