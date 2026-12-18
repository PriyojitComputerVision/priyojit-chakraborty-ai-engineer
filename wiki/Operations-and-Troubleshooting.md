# Operations and troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Every answer is "I can't verify that from Priyojit's resume" | The search tool's input schema rejects the injected runtime (`extra="forbid"`), so every search fails | Keep `ResumeSearchInput` at `extra="ignore"`; `tests/test_agent.py` covers it |
| "Resume chat is temporarily unavailable" locally | `DATABASE_URL` empty or the database is unreachable | Point `DATABASE_URL` at Neon (see [Local setup](Local-Setup)); set `AUTO_REINDEX=false` to skip the start-up index check |
| Read-aloud mispronounces a term | Term missing from the voice's list | Add it in `static/app.js`: `NATURAL_SAY_AS` (Edge/Apple natural voices), `SAY_AS` (older desktop voices; Android derives `PHONE_SAY_AS` from it) |
| Site won't load on a phone, but works in incognito | A `Clear-Site-Data: "cache"` header sent to returning visitors after a deploy; Chrome can stall the load while clearing | Never send `Clear-Site-Data` (`_reset_stale_visitor` only resets cookies; a test guards it). `Cache-Control: no-cache` already refreshes files |
| Nothing works on an older iPhone (chat won't open) | A regex lookbehind (`(?<=…)`, `(?<!…)`) in `static/app.js`; Safari before iOS 16.4 can't parse it, so the whole script fails | Use a captured leading character instead; a test keeps lookbehinds out of the front-end scripts |
| A chat cartoon (agent, postman) is drawn huge | A CSS rule gave `.cartoon` `position: relative`; it is a `<span>`, so it became inline and its 36×39 px size was ignored | Keep `.cartoon` absolutely positioned (or `display: block` / `inline-block` where it sits in the flow) |
| No mic button in the chat | The browser has no speech recognition (Firefox), or the page isn't on HTTPS / localhost | Expected: the note under the box says voice input works in Chrome, Edge and Safari. Use one of those, over HTTPS |
| Echo says "I can't hear you" and the mic is crossed out | Microphone permission is blocked for the site (or, in Safari, Dictation is off) | Allow the microphone in the browser's site settings (the 🔒 or 🎤 icon in the address bar); in Safari also turn on Dictation. The mic comes back on by itself |
| Voice input gets a resume term wrong ("lang chain", "e pam") | The speech engine splits or mishears it | Add a pattern to `VOICE_TERMS` in `static/app.js` |
| Voice input never starts in production, though it works locally | `Permissions-Policy` doesn't allow `microphone=(self)` | Keep `microphone=(self)` in the security headers in `app/main.py` (a test checks it) |
| A+ / A− change nothing | The browser has no CSS `zoom` (Firefox before 126) | Update the browser; the font styles still work |
| The font style shows on the home page but not on the privacy page or viewer | The page doesn't load `static/text-prefs.js`, or the browser blocks storage | Keep `<script src="/static/text-prefs.js">` in the page's `<head>` (a test checks the three pages) |
| An English question is refused as "English only" | Two or more words from the foreign word list outnumber English words | Adjust `_FOREIGN_WORD_LIST` / `_ENGLISH_WORD_LIST` in `app/conversation.py` and the same sets in `static/app.js` (a test checks they match) |
| Resume download answers 503; no citations or certificates after a deploy | The PDF isn't in the image and storage couldn't be reached at startup | Check the storage settings (`AWS_ENDPOINT_URL_S3`, keys, bucket) and restart, or upload the PDF in `/admin` |
| `/admin` upload says the resume "couldn't be saved to storage" | The storage upload failed, so the new PDF was not published (the previous one is still live) | Check the storage settings and the server logs, then upload again |
| `/admin` upload answers "The request is too large." (HTTP 413) | The file is over `ADMIN_MAX_UPLOAD_BYTES` (5 MB) | Export a smaller PDF (the resume is about 100 KB), or raise the setting on Render |
| `/admin` upload says "Only PDF files can be uploaded" | The file wasn't sent as `application/pdf` or its name doesn't end in `.pdf` | Export the resume as a PDF and upload that file |
| Re-index fails: `Access to non-application tables: ['pg_attribute']` (or `Command statements are not allowed`) | The SQL guard refused a schema-setup statement | Fixed: the guard allows the exact setup statements during maintenance only (see [Security → SQL guard](Security#sql-guard)). Restarts no longer rebuild a non-empty index; upload the resume to rebuild |
| Every question is refused as out of scope | Index empty or stale | `uv run python -m scripts.check_drift`; re-index with `uv run python -m app.ingest` |
| Chatbot asleep: "My work is over and I'm too tired. Can we talk tomorrow, after 5:30 AM IST?" (then Bruno: "Sorry, they're tired.") | 150 site calls used (3 keys × 50), or OpenRouter's free quota exhausted | Wait for the refill time shown (00:00 UTC, 5:30 AM IST), or add OpenRouter credits |
| Answers slow down at busy times; logs say "Every OpenRouter key is at its per-minute limit; waiting" | All three keys sent 20 requests in the last minute (`OPENROUTER_KEY_REQUESTS_PER_MINUTE`), so requests wait for a free slot | Expected under load: nothing fails. Frequent: add credits or keys |
| The site takes ~50 s to open after a quiet spell | Render's free plan slept after 15 idle minutes | The app pings itself every 10 min (logs "Keep-awake: pinging the site every 600 s." at start-up). If it still sleeps: check `RENDER_EXTERNAL_URL` is set (Render sets it), `KEEP_AWAKE_ENABLED` is not false, and look for "Keep-awake ping failed" in the logs; the `keep-awake.yml` workflow is the backup |
| "I'm a little swamped right now" | All three keys returned a per-minute 429 | Wait a minute; keys rest 60 s each. Frequent: lower traffic or add credits |
| Fever agent: "couldn't open Priyojit's resume" | Search failed after `TOOL_RETRY_ATTEMPTS` | Check the database (`/api/health`) and server log |
| Fever agent: "under the weather" | Agent error or dead-lettered question | Server log; `/api/queue` shows `dead_letter.recent` (no question text) |
| Visitor count stays at 0 or the admin card says "unavailable" | `site_visitors` not created (DB down at startup), or only bots/scripts visited | Restart once the DB is up; open the site in a normal browser (bots are not counted) |
| **Top 10 visitor locations** is empty, or every visitor is "unknown" | The DB-IP data isn't imported yet (the first import runs in the background after start-up and takes a few minutes), the download failed, or visitors came from local/private addresses (local runs are always unknown) | Look for the import lines in the log, or run `uv run python -m app.geoip import`; on Render check `FORWARDED_ALLOW_IPS=*` so the real visitor address is seen |
| Many visitors listed as "opted out" | Their browsers send Global Privacy Control or Do Not Track (Brave, some Firefox and DuckDuckGo setups) | Expected: no lookup is done for them, by design |
| Admin shows "🧹 Database refreshed on …" | The database reached `DB_REFRESH_AT_BYTES` (0.4 GB), so logs older than `DB_REFRESH_KEEP_DAYS` were pruned | Nothing to do. If it repeats often, lower `DB_REFRESH_KEEP_DAYS` or the log limits (`CHAT_LOG_MAX_CONVERSATIONS`, `FEEDBACK_MAX_ROWS`) |
| Database size stays near the limit after a refresh | Most of the space is data that is never pruned (resume index, IP location data ≈ 0.1 GB, visit counts) | Check sizes in Neon → Tables; the refresh only prunes logs |
| My visit stays "unknown" for today | It was counted before the IP data loaded | Reload the page once the admin panel shows the IP data month: a reload fills it in (up to `VISITOR_PLACE_RETRIES` times a day) |
| **Refresh database now** or **Reload IP location data** is greyed out | That job is already running (the automatic check or an earlier press) | Wait; the status line updates on its own |
| No refresh buttons or Excel link on the panel | The admin login is over 8 hours old, so its grants (`admin:refresh_database`, `admin:refresh_ip_data`, `admin:export_reports`) no longer apply | Sign out and in again |
| **Download all reports (Excel)** answers 503 | The database was unreachable | Try again once `/api/health` shows the database up |
| LangSmith shows no traces | `LANGSMITH_API_KEY` missing or wrong on Render, or `LANGSMITH_PROJECT` set beside `LANGSMITH_AGENT_ID`/`LANGSMITH_AGENT_ENVIRONMENT` (LangSmith then traces nothing: `EnvAddressError … neither outranks the other` in the log; the app now drops the project) | Check `/api/health`: `tracing_client` should be `on`, `tracing_destination` `agent resume / production` and `tracing_upload_errors` 0; tracing` should be `on` and `tracing_project` `resume-production`. `off` means the startup check failed (the log says why, e.g. HTTP 401: wrong key); `not configured` means no key |
| Admin tracing card says "LangSmith answered HTTP 410", or tracing went `off` with HTTP 410 in the log | LangSmith retired (or is briefly switching off, a "brownout") an API endpoint the app calls | The app uses the v2 endpoints (`/api/v2/sessions`, `/api/v2/runs/query`). If a 410 still appears, LangSmith → Settings → Deprecated API Usage lists the endpoint and key still calling old ones; restart the service to turn tracing back on |
| Thumbs up/down says "This answer can no longer be rated" | The answer is older than 6 hours, the server restarted, or the cookie changed (new session) | Ask again and rate the new answer |
| **Answer feedback** is empty or "unavailable" | No ratings yet, `answer_feedback` not created (DB down at startup), or `FEEDBACK_MAX_ROWS=0` | Restart once the DB is up; check the setting |
| Downloads or link clicks stay at 0, or "unavailable" | `link_clicks` not created (DB down at startup), the clicks came from bots, or the same browser clicked the same link again that day | Restart once the DB is up; test in a normal browser; each link counts once per browser, place and day |
| A download shows up as "Direct link" | No referring page: typed, bookmarked, or opened from an app, email or PDF | Expected. Share links with `?from=` only for the site's own buttons |
| No LLM call count on the admin card | The admin session lacks `admin:view_llm_usage` (stale login) | Sign out and in again |
| Daily counter back at 0 after a deploy | `openrouter_key_usage` not created (DB down at startup) | Restart once the DB is up; counts are re-sent after an outage |
| HTTP 429 "server can take right now" | Memory above `MEMORY_SOFT_LIMIT_MB` | Normal under bursts; if frequent, lower `CHAT_QUEUE_PARTITIONS` or `MAX_CONVERSATION_SESSIONS` |
| Render restarts (out of memory) | Limit too close to 512 MB | Lower `MEMORY_SOFT_LIMIT_MB` (e.g. 380) or `WORKER_THREADS`; keep `MALLOC_ARENA_MAX=2` in the Dockerfile |
| Render restarts with no deploy | Free tier slept (no traffic for 15 min) | Check **Actions → Keep Render awake** runs every 5 min and `RENDER_URL` is set |
| Admin popup doesn't open, goes to `/admin` and shows **Not allowed** | `/admin/session` refused (admin not configured, or not same-origin), or JavaScript is off | Set `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH`, and sign in from the home page with JavaScript on: `/admin` has no sign-in form of its own |
| **Not allowed** when opening `/admin` | Not signed in, or the sign-in is over 8 hours old | Expected: sign in from the home page's lock icon |
| Search Console can't verify the site | `GOOGLE_SITE_VERIFICATION_FILE` not set on Render (the Blueprint sets it; a service created by hand needs it under **Environment**), or a different file name | Open `/<file name>`: it must show `google-site-verification: <file name>`. Set the exact name Search Console gives, redeploy, verify again |
| Site shows light (or dark) when I expected the other | It follows the device's setting until the sun/moon button is used; the choice is then kept per browser | Click the sun/moon button in the header; clearing the site's data returns to the device's setting |
| **Page not found** in the browser | The address doesn't exist (typo, old link) | Expected; the page goes to the home page by itself after `STOP_PAGE_REDIRECT_SECONDS` (or click the button). API calls get a JSON 404 instead |
| Admin popup: "Too many failed attempts" | 5 wrong passwords in this browser session | Close the browser (new session) and try again |
| Admin popup: "Too many failed sign-in attempts. Try again in 15 minutes." | 10 wrong passwords from one address, or 30 from everyone, in 15 minutes (the log says "Admin sign-in paused") | Wait 15 minutes, or restart the service to clear the count. Often: someone is guessing the password |
| PDF links point to the app, not storage | Storage unreachable, so `auto` fell back to local | Check `AWS_ENDPOINT_URL_S3`, `S3_REGION`, keys and bucket; upload with `app.ingest` |
| `InvalidAccessKeyId` from storage | Neon keys sent to AWS | Set `AWS_ENDPOINT_URL_S3` to the Neon storage endpoint |
| WebSocket fails on Render | App doesn't see https | `FORWARDED_ALLOW_IPS=*` and `PUBLIC_BASE_URL` set to the https URL |
| Admin upload lost after redeploy | Old build without storage restore | Deploy the current `main`; uploads are restored from storage on start |
| Visitors see "new resume coming soon" for a long time | Re-index failed or is slow | `/admin/status`; the backup PDF is restored on failure |
| No contact emails | SMTP not configured | Set `SMTP_*` and `CONTACT_NOTIFY_TO`; messages are always in `/admin` |
| CI red on warnings | A dependency deprecated something | pytest treats warnings as errors; fix the call site |
| Push to `main` not live | CI failed, or CD failed | Open **Actions → CD**; see [Deployment on Render → Troubleshooting](Deployment-on-Render#troubleshooting-the-first-deploy) |
| `GH013: Repository rule violations` on push | `main` accepts pull requests only | Push a branch and open a PR ([workflow](Deployment-on-Render#6-protect-main-pull-requests-only)) |
| PR "Merge" button disabled | A required check failed, is pending, or the branch is out of date | Fix the check, or click **Update branch** |
| Which version is live? | — | `curl https://<your-app>.onrender.com/api/health` → `commit` is the deployed sha |

## Visitor locations

Places come from DB-IP's free "IP to City Lite" data (CC BY 4.0), kept in Neon
rather than in a file, so the Docker image needs nothing extra:

- `geo_places`: one row per place (country code, country, state, city); id 0 is
  "unknown".
- `geo_ip_blocks`: the 7 million address ranges, packed 512 to a row (start
  addresses as `bytea`, place ids as `INTEGER[]`), about 0.1 GB. A lookup reads one
  row and does a binary search inside it.
- `geo_import`: the month loaded and when.

At start-up, and then every `GEOIP_CHECK_HOURS` (24), the app imports the data
if none is loaded or it is older than `GEOIP_REFRESH_AFTER_DAYS` (35): it
downloads this month's file (or last month's) from `GEOIP_DOWNLOAD_URL`, loads it
in one transaction, and deletes the download. Old data stays in use until the new
import commits. The admin panel shows the month loaded and has a **Reload IP
location data** button (one import at a time). A visit counted before the data
loaded gets its place on a later reload that day. To import by hand:

```powershell
uv run python -m app.geoip import
```

## Useful commands

```powershell
uv run python -m app.geoip import
uv run python -m scripts.list_contacts
uv run python -m scripts.check_drift --json
uv run python -m scripts.evaluate_golden --smoke
curl https://<your-app>.onrender.com/api/health
```

Logs: Render dashboard → service → Logs. Scripts log through Python `logging`;
set `LOG_LEVEL=DEBUG` for more detail.
