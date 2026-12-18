# Privacy notice

The live site serves this notice at `/privacy` (source:
[`templates/privacy.html`](./templates/privacy.html)). The table below summarises
what the code collects, so the two can be kept in step.

| Data | Purpose | Where | Retention | Setting |
| --- | --- | --- | --- | --- |
| Signed session cookie (random ID, question count, random visitor ID) | 5-question limit, conversation continuity, counting each visitor once | Browser | 30 days | — |
| Visitor count (a one-way hash of the random visitor ID, and the day; bots not counted) | The visitor total Tilly reports in the agent family, and the admin panel; counted since 12 Dec 2026 | Neon Postgres (`site_visitors`) | Kept for the all-time total | — |
| Visitor place (country, state, city that the IP address points to; or "opted out" / unknown), stored with that day's visit | Admin panel and Excel report: the top 10 places visited from | Neon Postgres (`site_visitors`) | Kept with the visit count | — |
| Resume downloads and profile link clicks (the link: resume PDF, LinkedIn, GitHub, email or phone; where it was clicked, e.g. "Header", "Chat answer", or the referring site's name such as linkedin.com; the day and time; bots not counted) | Admin panel: how often the resume is downloaded and the profile links are used, on the website and in the chatbot | Neon Postgres (`link_clicks`) | Kept for the all-time totals | — |
| Conversation | Follow-up questions | Server memory only | Until restart; max 200 sessions (LRU) | `MAX_CONVERSATION_SESSIONS` |
| Redacted question + answer | Semantic cache | Neon Postgres | 72 h | `SEMANTIC_CACHE_TTL_HOURS` |
| Chat history (redacted question, answer, outcome, cited pages, time, hashed session ID; blocked prompts replaced by a placeholder) | Admin review of answer quality (admin panel, live view) | Neon Postgres | Latest 60 conversations | `CHAT_LOG_MAX_CONVERSATIONS` (0 = off) |
| Answer feedback, only when a visitor presses 👍 or 👎 (the rating; the visitor's comment as written; the question **as typed, not redacted**, even if it was blocked, plus its redacted version; the answer; outcome; block reasons; time; hashed session ID) | Admin review of why an answer was rated badly (admin panel, live view) | Neon Postgres (`answer_feedback`) | Newest 1000 ratings | `FEEDBACK_MAX_ROWS` (0 = off) |
| Exact-repeat answers, query embeddings | In-process caches | Server memory | 1 h / 24 h | `ANSWER_CACHE_TTL_SECONDS`, `EMBEDDING_CACHE_TTL_SECONDS` |
| Contact form (name, email, message) | Reply to the visitor | Neon Postgres (+ optional SMTP email) | 365 days | `CONTACT_RETENTION_DAYS` |
| Audit events (action, outcome, hashed session ID; never question or answer text) | Security, abuse prevention, drift metrics | Neon Postgres | 180 days | `AUDIT_RETENTION_DAYS` |

**Processors:** OpenRouter and its model provider receive the redacted question;
free endpoints may log prompts. Neon (US) stores data. Render (US) hosts the
site. An email provider is used only if SMTP is configured. Voice input uses the
browser's own speech recognition (Chrome and Edge send the audio to Google's or
Microsoft's speech service, Safari to Apple's or the device); the site never
receives audio, only the text the visitor sends.

**Redaction:** card numbers are removed before a question is embedded, sent to
the model, or cached. Email addresses and phone numbers are kept as typed (in
questions and answers): visitors share their own on purpose, and the assistant
gives Priyojit's contact details from his resume. Do not type contact details
you do not want stored with the question.

**Feedback is the exception:** when a visitor rates an answer, the question is
stored exactly as typed, before redaction (card numbers included), with the
comment as written, so the admin can see why an answer was rated badly. Only
the admin can read it, and only the newest `FEEDBACK_MAX_ROWS` ratings are kept.

**Not used:** analytics services, advertising, tracking pixels, third-party cookies.
The visitor count and the download and link-click counts are first-party: no IP
address, user agent, visitor ID or page history is stored with them.

**Visitor place:** the IP address is used once, in memory, to look up the place in
a copy of the DB-IP "IP to City Lite" database kept in Neon (`geo_places`,
`geo_ip_blocks`; refreshed monthly). It is never stored, logged or sent to a
location service. Local and private addresses are "unknown". A browser that sends
Global Privacy Control (`Sec-GPC: 1`) or Do Not Track (`DNT: 1`) gets no lookup:
the visit is still counted, as "opted out". A reload on the same day may look the
place up again (up to `VISITOR_PLACE_RETRIES` times) only if it is still unknown;
the address is again used only for the lookup.

**Database refresh:** if the database reaches `DB_REFRESH_AT_BYTES` (0.4 GB), or
the admin presses **Refresh database now**, rows older than
`DB_REFRESH_KEEP_DAYS` (30) are deleted early from audit events, chat
history, the semantic cache, answer feedback and the daily usage tables. Visit
counts, places, link clicks, contacts and certificates are never pruned.

**Requests:** to get a copy of, or delete, contact messages, use the email
address in the site's contact section. Requests are handled
within 30 days, in line with India's DPDP Act 2023 and the GDPR where it applies.

If you change what is collected or how long it is kept, update both this file and
`templates/privacy.html`.
