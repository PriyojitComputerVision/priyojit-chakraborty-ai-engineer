# Security

## Guardrails

| Stage | Checks |
| --- | --- |
| Pre (user input) | Strip invisible characters; redact emails, phone numbers and card numbers; block jailbreaks, indirect injections and SQL injection |
| Retrieval | Sanitize resume passages against data poisoning and fence them as untrusted text |
| Post (answer) | Block prompt leakage; every claim must cite a real source, or the answer fails closed |

LangChain PII middleware also redacts inside the agent loop.

## Access control

RBAC/ABAC applies only where it matters:

- **Tool level:** `tool:search_resume` requires the visitor role and the
  resume-question purpose.
- **Admin level:** dashboard, messages, upload and certificates require the admin
  role, an authenticated session, and a login younger than 8 hours.

Access is denied by default.

## SQL guard

Every statement is parsed with sqlglot before it runs:

- one statement only, app tables only, no dangerous functions;
- `DROP`, `TRUNCATE`, `CREATE` and `ALTER` only inside the ingestion
  maintenance context;
- `DELETE` and `UPDATE` need a `WHERE` clause.

## Crawlers and scraping

- `robots.txt` disallows AI and SEO crawlers everywhere. Other crawlers may index
  the home page only.
- Known AI crawlers get **403** on every route. Scraping clients and blank user
  agents get 403 on data routes.
- `X-Robots-Tag: noindex…` is set on all data routes. The home page gets
  `noarchive, noai`.
- `sitemap.xml` lists the home page only. `ALLOW_SEARCH_INDEXING=false` hides the
  whole site from search.
- `/.well-known/security.txt` follows RFC 9116.

## Web

- CORS is same-origin by default. Extra origins must be exact `https` origins,
  allowed `GET` only, with no credentials.
- Headers: CSP, COOP/COEP/CORP, `X-Frame-Options: DENY`, `nosniff`.
- `/docs` and the OpenAPI schema are disabled. WebSockets must be same-origin.
- Audit events never contain question or answer text.

## Secrets

Secrets live only in the local `.env` (git-ignored) and in Render's environment.
The admin password is stored only as a PBKDF2 hash (390,000 iterations).
