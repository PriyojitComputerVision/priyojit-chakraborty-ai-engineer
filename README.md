# Priyojit Chakraborty — Resume site

[![LinkedIn](https://img.shields.io/badge/LinkedIn-priyojit--chakraborty--computer--vision-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/)
[![GitHub](https://img.shields.io/badge/GitHub-PriyojitComputerVision-181717?logo=github&logoColor=white)](https://github.com/PriyojitComputerVision)
[![Live site](https://img.shields.io/badge/Live-onrender.com-46E3B7?logo=render&logoColor=white)](https://priyojit-chakraborty-ai-engineer.onrender.com)

A responsive resume portfolio with a resume-only AI assistant. Visitors can read the
resume, download the PDF, browse certificates, leave a message, and ask the
assistant questions that it answers with page-level citations.

- **Assistant:** LangChain `create_agent` on OpenRouter, with one read-only resume
  search tool. Answers stream live and show the agent's thought process (guardrails,
  scope, cache, search, evidence, draft, verify).
- **Suggested questions:** the frequently asked questions, including "Can you
  summarize Priyojit's resume?", have stored, cited answers built from the resume.
  These answers are served instantly, without the model, and don't count towards
  the 5 questions per session. Three of them cover details Priyojit shared beyond
  the resume (1.5 years as a tech lead managing teams of 7+, agile and sprint
  planning, the RFP/RFQ process, Forward Deployed Engineer mindset, rapid AI solution building,
  end-to-end pipelines and teams, integration layers such as MCP and A2A,
  self-driven projects with CI/CD and cyber security, and a 60-day negotiable
  notice period). These are labelled as not from the resume and carry no citations.
- **Spelling mistakes:** questions like "whats his notise period" or "sumarize the
  resume" are corrected against the FAQ vocabulary before matching. The stored
  answers are also appended to the agent system prompt (generated from
  `app/faq.py`), so the model answers from them directly; notes Priyojit shared
  are cited with `[P#]` markers, which are replaced by a "not part of the resume" note.
- **Admin login:** the lock icon in the header and "Admin login" in the footer open
  a sign-in popup on the main page (`/admin` is the no-JavaScript fallback).
- **Resume requests:** "Can I get his resume?" and similar get a download link to
  the PDF plus the summary.
- **Streaming:** stored answers, cache hits and refusals stream word by word like
  the model's answers, with markdown rendered as it arrives.
- **Updates reach every visitor:** asset links carry a content hash and pages are
  revalidated (`Cache-Control: no-cache`). After a deploy, a returning visitor's
  first page load clears the site's cache (`Clear-Site-Data: "cache"`) and
  cookies (fresh chat session; the admin signs in again). Open tabs check
  `/api/health` every 5 minutes and reload, or show a Refresh notice if a chat
  or typing is in progress.
- **Retrieval:** PostgreSQL + pgvector hybrid search (cosine vector search and
  full-text search fused with reciprocal rank fusion).
- **Admin panel:** read contact messages, replace the resume PDF (re-indexed
  automatically), and review certificates.
- **Built for a 512 MB host** (Render free tier): memory-aware HTTP 429 load
  shedding, bounded queues and caches.

![Home page of the resume site](docs/images/ui-home.png)

## Contents

1. [Architecture](#architecture)
2. [Requirements](#requirements)
3. [Run locally](#run-locally)
4. [How a question is answered](#how-a-question-is-answered)
5. [Limits and the daily budget](#limits-and-the-daily-budget)
6. [Running on 512 MB (Render)](#running-on-512-mb-render)
7. [Guardrails and access control](#guardrails-and-access-control)
8. [Admin panel](#admin-panel)
9. [Resume PDF delivery (S3 or local)](#resume-pdf-delivery-s3-or-local)
10. [Crawlers, robots.txt and CORS](#crawlers-robotstxt-and-cors)
11. [Evaluation and drift](#evaluation-and-drift)
12. [Deploy to Render (from GitHub)](#deploy-to-render-from-github)
13. [CI](#ci)
14. [Docker](#docker)
15. [Checks](#checks)

## Architecture

End-to-end flow, from a git push to an answer streamed back to the visitor (GitHub renders this diagram; a static copy is in
[`docs/images/architecture.svg`](docs/images/architecture.svg)):

```mermaid
flowchart TD
    %% ---------- Delivery ----------
    subgraph DEV["Build and deploy"]
        direction LR
        GIT["Pull request merged into main<br/>(direct pushes blocked)"] --> CI["GitHub Actions CI<br/>ruff · bandit · pytest<br/>admin eval · Docker smoke"]
        CI -- "green" --> CD["GitHub Actions CD<br/>Render deploy hook (ref = sha)<br/>wait for /api/health commit"]
        CD --> RENDER_BUILD["Render builds Dockerfile"]
    end

    %% ---------- Edge ----------
    V(["Visitor browser"]) -- "HTTPS / WSS" --> EDGE
    A(["Admin browser"]) -- "HTTPS" --> EDGE
    RENDER_BUILD -.-> EDGE

    subgraph APP["Render web service · FastAPI · 1 worker · 512 MB"]
        EDGE["Middleware<br/>AI-crawler / scraper 403<br/>memory check → 429 + Retry-After<br/>security headers · X-Robots-Tag · CORS"]
        EDGE --> PAGES["/ · /privacy · robots.txt<br/>sitemap.xml · security.txt"]
        EDGE --> PDF["/api/resume/*<br/>presigned URL or local PDF"]
        EDGE --> ADMIN["/admin<br/>RBAC/ABAC · CSRF"]
        EDGE --> WS["/api/chat/stream"]

        WS --> GATE{"Updating? Daily limit?<br/>Overloaded? Session 5/5?"}
        GATE -- "blocked" --> MSG["Friendly message<br/>(not counted)"]
        GATE -- "ok" --> PRE["Pre-guardrails<br/>redact PII/cards · block jailbreak & SQLi"]
        PRE --> Q[["Kafka-style queue chat.requests<br/>partition = session · offsets · backpressure"]]
        Q --> SOCIAL{"Greeting or<br/>personal topic?"}
        SOCIAL -- "yes" --> FIXED["Social reply / 'Priyojit is the right person'"]
        SOCIAL -- "no" --> SCOPE{"Scope gate<br/>similarity ≥ 0.12?"}
        SCOPE -- "no" --> REFUSE["Out-of-scope refusal"]
        SCOPE -- "yes" --> CACHE{"TTL cache /<br/>semantic cache hit?"}
        CACHE -- "hit" --> STREAM
        CACHE -- "miss" --> AGENT["LangChain agent<br/>summarization · PII · call limits"]
        AGENT -- "tool: search_resume<br/>(RBAC/ABAC)" --> HYBRID["Hybrid retrieval<br/>pgvector cosine + full text → RRF<br/>poisoning sanitizer"]
        HYBRID --> AGENT
        AGENT --> POST["Post-guardrails<br/>prompt-leak block · citation check"]
        POST --> STREAM["Stream tokens + thought steps<br/>to the browser"]
        STREAM --> V

        ADMIN --> UPLOAD["Upload PDF → atomic swap<br/>→ background re-index → rollback on failure"]
        ADMIN --> REVIEW["Messages · certificate approval"]
    end

    %% ---------- External services ----------
    subgraph EXT["Managed services"]
        OR["OpenRouter<br/>Nemotron LLM + embeddings"]
        PG[("Neon Postgres<br/>chunks + vectors · semantic cache<br/>daily counter (IST) · contacts<br/>certificates · audit")]
        S3[("Neon storage (S3 API)<br/>resume PDF + SHA-256")]
    end

    SCOPE -. "embed question" .-> OR
    AGENT -. "chat completion" .-> OR
    HYBRID -.-> PG
    CACHE -.-> PG
    REVIEW -.-> PG
    UPLOAD -.-> S3
    UPLOAD -.-> PG
    PDF -.-> S3

    %% ---------- Offline quality loop ----------
    subgraph EVAL["Evaluation and drift (offline)"]
        GOLD["Golden datasets<br/>LLM judge 1–10, pass ≥ 8<br/>Precision@5 · Recall@5 · MRR"] --> DRIFT{"check_drift"}
        DRIFT --> VERDICT["NO DRIFT / EMBEDDING / DATA / MODEL drift<br/>exit code 0 / 4 / 8 / 16"]
    end
    PG -.-> DRIFT
    OR -.-> GOLD
```

## Requirements

- Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker (for PostgreSQL)
- Two OpenRouter API keys (chat and embeddings) from <https://openrouter.ai/settings/keys>
- Optional: an S3 bucket you own, and SMTP credentials for email notifications

Default models (both free tier): LLM `nvidia/nemotron-3-ultra-550b-a55b:free`,
embeddings `nvidia/nemotron-3.5-embed-1b:free` (2,048 dimensions). The free tier
allows 50 requests a day across all free models; buying OpenRouter credits raises
that to 1,000.

## Run locally

1. Install dependencies:

   ```powershell
   uv sync
   ```

2. Start PostgreSQL with pgvector:

   ```powershell
   docker volume create resume-postgres-data
   docker run -d --name resume-postgres `
     -e POSTGRES_DB=resume -e POSTGRES_USER=resume -e POSTGRES_PASSWORD=resume `
     -p 5432:5432 `
     --mount source=resume-postgres-data,target=/var/lib/postgresql/data `
     pgvector/pgvector:pg16
   ```

3. Copy `.env.example` to `.env` and fill in at least both OpenRouter keys and a
   long random `SESSION_SECRET`. Every setting is documented in
   [`.env.example`](./.env.example). `.env` is git-ignored; never commit it.

4. Set the admin login (stores only a PBKDF2 hash in `.env`):

   ```powershell
   uv run python -m scripts.set_admin_password --username you@example.com
   ```

5. Index the resume (`--skip-upload` skips the S3 upload):

   ```powershell
   uv run python -m app.ingest
   ```

   The PDF is split into 2,000-character chunks with 500-character overlap,
   embedded, and stored with full-text vectors. After this, the app re-indexes by
   itself whenever the PDF's SHA-256 changes (`AUTO_REINDEX=true`).

6. Start the site:

   ```powershell
   uv run resume
   ```

   It opens <http://127.0.0.1:8000>. Press Ctrl+C to stop.

## How a question is answered

1. **Queue.** The question goes on a Kafka-style in-process log (`chat.requests`).
   It is keyed by session, so one visitor's questions stay in order, and is
   consumed by a fixed number of partitions. Visitors see their queue position.
2. **Pre-guardrails.** Invisible characters are stripped. Emails, phone numbers and
   credit-card numbers are redacted. Jailbreak and SQL-injection attempts are
   blocked.
3. **Personal topics.** Questions about salary, compensation or job switching get:
   "Priyojit is the right person to answer this, not me…", pointing to the contact
   form and LinkedIn. Notice period questions get a stored answer (60 days,
   negotiable).
4. **Scope gate.** The question is embedded. If its best similarity to the resume is
   below `RESUME_RELEVANCE_THRESHOLD` (0.12), it is refused. Follow-ups are
   retried with the previous question as context.
5. **Caches.** An exact-repeat TTL cache (1 h) is checked first, then the PostgreSQL
   semantic cache (similarity ≥ 0.96, 72 h TTL). Query embeddings are cached for
   24 h.
6. **Agent.** One resume search per turn (at most 1 tool call and 3 model calls).
   Retrieved passages are sanitised against data poisoning and fenced as untrusted
   text.
7. **Post-guardrails.** Prompt leakage is blocked. Every factual claim must cite a
   real source, or the answer fails closed.

Conversation memory is per signed browser session (LangGraph `InMemorySaver` with
summarization middleware). It resets when the process restarts, so run a single
app worker.

## Limits and the daily budget

| Limit | Default | What the visitor sees |
| --- | --- | --- |
| Questions per session | 5 (`SESSION_QUESTION_LIMIT`) | "Unfortunately the number of calls for this session has expired, you can try with a new session or call Priyojit and get more details" |
| Site-wide model calls per day | 50 (`OPENROUTER_DAILY_MAX_CALLS`) | Remaining count and reset time in IST. When used up, the chatbot shuts down (a sleeping-agent animation) and asks visitors to contact Priyojit. |
| Contact messages per session | 3 | HTTP 429 |
| Server memory | 420 MB (`MEMORY_SOFT_LIMIT_MB`) | HTTP 429 with a retry countdown; see the next section |

**The day is India Standard Time.** The site counter resets at 12:00 AM IST.
OpenRouter's own free quota resets at 00:00 UTC (5:30 AM IST). If OpenRouter runs
out first, the chatbot pauses until then and the UI shows that time. Cache hits,
FAQ answers and refusals do not use the daily budget.

## Running on 512 MB (Render)

If a Render free instance goes over 512 MB, it is killed and every visitor loses
their conversation. To avoid that, the app refuses *new* expensive work before
memory runs out:

- Chat, contact and resume-upload requests get **HTTP 429** with `Retry-After: 30`
  once resident memory passes `MEMORY_SOFT_LIMIT_MB` (420). Garbage is collected
  before refusing. Pages, session info and PDF downloads keep working.
- The visitor sees: "Unfortunately, the assistant is handling more requests than
  this small server can take right now. Your question was not counted…". Their
  question stays in the input box, and a countdown re-enables Send.
- A refused or queue-full question is **not** counted against the visitor's 5.
- At most 2 questions run at once (`CHAT_QUEUE_PARTITIONS`), with up to 10 waiting
  per partition (`CHAT_QUEUE_CAPACITY`).
- At most 200 conversations are kept in memory (`MAX_CONVERSATION_SESSIONS`); the
  least recently used one is dropped.
- Caches are bounded: 512 query vectors stored as float32, 512 answers, 48
  certificate icons.

Recommended Render settings: one instance, one worker (`uv run resume`), and the
defaults above. Lower `MEMORY_SOFT_LIMIT_MB` if you still see restarts.

## Guardrails and access control

- **RBAC/ABAC, only where it matters:** at the agent's tool boundary
  (`tool:search_resume`, visitor role, resume-question purpose) and in the admin
  panel (admin role, plus a login younger than 8 hours). Access is denied by
  default.
- **AST-based SQL guard:** every SQL statement is parsed with `sqlglot` before it
  runs. Only one statement is allowed, only the app's tables, and no dangerous
  functions. `DROP`, `TRUNCATE`, `CREATE` and `ALTER` are allowed only inside the
  ingestion maintenance context. `DELETE` and `UPDATE` need a `WHERE` clause.
- **Audit trail:** each event records the actor, a hashed session ID, the action
  and the outcome. Question and answer text is never stored. Events are kept for
  180 days.
- **Web security:** CSP, COOP/COEP/CORP and CSRF tokens on admin forms. CORS is
  same-origin by default. `/docs` and the OpenAPI schema are disabled.
- **No HTML injection, no console output:** the frontend sets text only with
  `textContent` (no `innerHTML`, `eval`, `document.write`), server HTML is
  escaped, and the CSP forbids inline scripts. There are no `console.*` calls;
  `tests/test_hardening.py` fails CI if either creeps in.
- **Static files load only inside the page:** opening `/static/*.js`, `.css` or
  the banner image directly returns 403, and CORP blocks embedding on other
  sites. Link-preview bots can still fetch the `og:image`. (Files the page uses
  still reach the visitor's browser and DevTools; this stops casual viewing and
  hotlinking.)
- **Redacted logs:** [`app/log_redaction.py`](./app/log_redaction.py) masks
  emails, phone numbers, credentials in URLs, API keys, signed-URL parameters,
  password hashes and the last part of visitor IPs in every log line, including
  uvicorn's access log and tracebacks.

## Admin panel

Open `/admin` and sign in with the credentials set in step 4. Login is locked after
5 failures.

- **Messages:** every contact-form submission is stored in PostgreSQL and listed
  here. Set the `SMTP_*` and `CONTACT_NOTIFY_TO` settings to also get each message
  by email. Messages can also be listed from the terminal with
  `uv run python -m scripts.list_contacts`.
- **Visitor chats (live):** the newest 50 conversations (`CHAT_LOG_MAX_CONVERSATIONS`),
  each with its questions, answers, outcome and cited pages, refreshing every
  5 seconds without a reload. Questions are stored after PII redaction, blocked
  prompts are not stored, and sessions appear only as a one-way hash.
- **Replace the resume:** upload a new PDF (max 10 MB, validated). It is swapped in
  atomically and re-indexed in the background. Meanwhile, visitors see a "new resume
  coming soon within 10 minutes" page with contact details. If indexing fails, the
  previous PDF is restored.
- **Certificates:** certificates found in the resume's CERTIFICATIONS section are
  extracted with Pydantic v2 models as *pending*. They appear on the site only after
  you approve them. You can also add certificates by URL. Icons are fetched from the
  certificate's site through an SSRF-safe proxy, with a letter badge as fallback.

## Resume PDF delivery (S3 or local)

`RESUME_PDF_DELIVERY` controls how the PDF and citation links are served:

- `auto` (default): short-lived S3 presigned URLs (SigV4) when a cached HeadObject
  check succeeds. Otherwise the app serves the PDF itself.
- `s3`: always use S3.
- `local`: always serve from the app. No AWS needed.

Presigned URLs only work when the bucket exists in `S3_REGION`, your account owns
it, and the keys are valid. Otherwise `auto` falls back to local serving, so
downloads keep working.

**S3-compatible storage (for example Neon storage):** set `AWS_ENDPOINT_URL_S3` to
the provider's endpoint and `S3_REGION` to its region (`us-east-2` for this Neon
project). The client then signs with SigV4 and uses path-style URLs. Without the
endpoint, requests go to AWS, which rejects Neon keys as invalid. Upload the PDF
with `uv run python -m app.ingest` (or the admin panel).

## Crawlers, robots.txt and CORS

robots.txt is only a request, so the rules are also enforced in
[`app/crawl_protection.py`](./app/crawl_protection.py):

| What | Behaviour |
| --- | --- |
| `robots.txt` | AI-training and SEO crawlers (GPTBot, ClaudeBot, CCBot, Google-Extended, PerplexityBot, Bytespider, AhrefsBot…) are told `Disallow: /`. Everyone else may crawl the home page only; `/api/`, `/admin`, `/.well-known/` and any URL with a query string are disallowed. |
| Enforcement | Known AI crawlers get **HTTP 403** on every route. Scraping clients (python-requests, Wget, headless browsers, SEO bots) and blank user agents get 403 on data routes. `robots.txt`, `security.txt` and `/api/health` stay reachable. |
| `X-Robots-Tag` | Data routes (API, PDF, admin, static): `noindex, nofollow, noarchive, nosnippet, noimageindex, noai, noimageai`. Home page: `noarchive, noai, noimageai`, so it is findable but never cached or used for AI training. |
| `sitemap.xml` | Lists only the home page, with `lastmod` taken from the resume PDF. |
| `security.txt` | RFC 9116 file at `/.well-known/security.txt` (`Contact`, `Expires`, `Canonical`, `Preferred-Languages`); `/security.txt` redirects to it. |

Set `ALLOW_SEARCH_INDEXING=false` to keep the whole site out of search engines.
In that case robots.txt becomes `Disallow: /` for everyone and the sitemap is
empty.

User-agent blocking stops honest bots and lazy scrapers, not a determined
attacker who fakes a browser. That case is covered by the other limits: per-session
quotas, the site-wide daily budget, same-origin WebSockets and CORS.

**CORS** is same-origin only by default. `CORS_ALLOWED_ORIGINS` accepts only
exact `https://host[:port]` origins (`http` only for localhost). Wildcards, paths
and plain `http` are rejected at startup. Even listed origins may only `GET` the
public JSON API, with no cookies or credentials. Chat, contact and admin `POST`s
never work cross-origin.

## Evaluation and drift

All run outputs go to the git-ignored `eval/results/` folder: reports,
`baseline.json`, and the embedding cache.

**Golden dataset**
([`eval/golden_dataset.jsonl`](./eval/golden_dataset.jsonl), 46 items): answers,
refusals, not-in-resume, social, deferrals, follow-ups and adversarial inputs.

```powershell
uv run python -m scripts.evaluate_golden --smoke                  # small daily subset
uv run python -m scripts.evaluate_golden --max-calls 45 --save-baseline
uv run python -m scripts.evaluate_golden --retrieval-only         # embeddings only
```

- **Retrieval:** Precision@5, Recall@5, MRR and Hit@5, measured separately on the
  raw **vector DB** ranking and on the **hybrid** ranking. Retrieved chunks are
  labelled relevant by page. Because the index can hold fewer than 5 chunks,
  Precision@5 divides by the number of chunks actually returned.
- **LLM-as-judge:** a Pydantic v2 model validates integer scores from 1 to 10 for
  correctness, groundedness, relevance, citation quality and overall. An item
  passes at overall ≥ 8 (`JUDGE_PASS_THRESHOLD`).
- **Budget:** runs are budget-aware. `--max-calls` stops before the daily quota
  runs out, and cached embeddings make re-runs nearly free.

**Admin evaluation** (offline, no API calls; 34 cases covering auth, ABAC, PDF
upload, certificate extraction and the SQL guard):

```powershell
uv run python -m scripts.evaluate_admin
```

**FAQ retrieval** (vector DB vs hybrid, @5):

```powershell
uv run python -m scripts.evaluate_retrieval
```

**Drift check.** It prints one verdict: embedding drift, data drift, model drift,
or no drift.

```powershell
uv run python -m scripts.check_drift                 # embedding + data drift
uv run python -m scripts.check_drift --model         # + golden smoke run vs baseline
uv run python -m scripts.check_drift --json | jq .label
```

| Verdict | Evidence |
| --- | --- |
| Embedding drift | Re-embedded chunks no longer match the stored vectors, the embedding model changed, or vector-DB Precision@5/Recall@5/MRR fell below the baseline |
| Data drift | The index is stale or empty, the similarity of production questions shifted (PSI/KS), or production outcome rates moved |
| Model drift | Golden pass rate, judge scores or citations fell below the baseline, or the LLM changed |

The exit code says which drift was found, so CI can act on it:

| Exit code | Meaning |
| --- | --- |
| 0 | No drift |
| 4 | Embedding drift |
| 8 | Data drift |
| 16 | Model drift |
| 1 / 2 | Crash / bad command-line arguments |

Combinations add up: 20 means embedding + model drift, and 28 means all three.
With `--json`, stdout holds only the JSON (`verdict`, `label`, `exit_code`,
`checks`); logs go to stderr.

Scripts log through Python `logging`. Set the level with `LOG_LEVEL` (default
`INFO`).

## Deploy to Render (from GitHub)

> Full step-by-step guide, with screens to expect, how to get the public URL,
> and first-deploy troubleshooting: [`wiki/Deployment-on-Render.md`](wiki/Deployment-on-Render.md).

The repository holds a Render Blueprint, [`render.yaml`](./render.yaml). Render
builds the [`Dockerfile`](./Dockerfile) straight from GitHub. Deploys are run by
GitHub Actions: when CI passes on `main`, the **CD** workflow
([`.github/workflows/cd.yml`](.github/workflows/cd.yml)) calls the service's
deploy hook for that exact commit, then polls `/api/health` until the new commit
is live. Render's own auto-deploy is off (`autoDeployTrigger: "off"`).

CD setup (once): copy **Render → Settings → Deploy Hook** into the GitHub secret
`RENDER_DEPLOY_HOOK`, and set the repository variable `RENDER_URL` to the
public URL. You can also redeploy by hand from **Actions → CD → Run workflow**.

1. Push to GitHub (already done for this repo).
2. In Render, choose **New → Blueprint**, connect GitHub, and pick this repository.
3. Render asks for the secret values marked `sync: false`. Copy them from your
   local `.env`:
   - `DATABASE_URL` (Neon)
   - `OPENROUTER_LLM_API_KEY` and `OPENROUTER_EMBEDDING_API_KEY`
   - `AWS_ENDPOINT_URL_S3`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (Neon storage)
   - `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH`
   - `PUBLIC_BASE_URL`: the service URL, e.g. `https://priyojit-chakraborty-ai-engineer.onrender.com`
   - Optional `SMTP_*` / `CONTACT_NOTIFY_TO`

   `SESSION_SECRET` is generated by Render. `SESSION_COOKIE_SECURE=true` and the
   512 MB settings are already in the Blueprint.
4. Click **Apply**. The first deploy indexes the resume into Neon if the index is
   missing or stale. The health check is `/api/health`.

How it fits the platform:

- **Port and proxy:** the app binds to Render's `$PORT` and trusts Render's
  HTTPS proxy headers (`FORWARDED_ALLOW_IPS=*`). It therefore sees `https`/`wss`,
  which the same-origin WebSocket check and secure cookies need.
- **Ephemeral disk:** Render wipes the filesystem on every restart and deploy. A
  resume uploaded through `/admin` is also stored in Neon storage with its SHA-256.
  On startup the app restores it before indexing, so the older PDF baked into the
  image never overwrites it. A newer PDF pushed through git still wins.
- **Region:** Ohio, the same AWS region as the Neon database and storage
  (`us-east-2`).
- **Free plan:** the service would sleep after 15 minutes idle, and the next
  visit would take ~30–60 s. The workflow
  [`keep-awake.yml`](./.github/workflows/keep-awake.yml) pings `/api/health`
  every 5 minutes to prevent that. Set the repository variable `RENDER_URL`
  (Settings → Secrets and variables → Actions → Variables) to enable it. One
  always-on service uses ~744 of Render's 750 free hours a month. In-memory
  conversations still reset on deploys; contact messages, the index, caches and
  the daily counter live in Neon and survive.

## CI

[`.github/workflows/ci.yml`](./.github/workflows/ci.yml) runs on every push and
pull request. Each job is a separate GitHub check:

| Check | What it runs |
| --- | --- |
| **ruff (lint)** | `ruff check`, with findings shown inline on the pull request |
| **bandit (security scan)** | `bandit -r app -ll` (medium and high severity) |
| **pytest (Python 3.12)** / **pytest (Python 3.13)** | The full test suite with coverage (fails below 70%) and warnings treated as errors. Each run's summary page shows passed/failed/skipped counts, coverage and any failing tests; JUnit and coverage XML are kept as artifacts for 14 days. |
| **admin golden evaluation (offline)** | `scripts.evaluate_admin`, 34 cases, no API calls |
| **docker (build + health check)** | Builds the image Render builds, starts it and waits for `/api/health`; runs only after all checks above pass |

No secrets are needed: tests stub the model, database, S3 and memory probes.
The CD workflow deploys `main` only when every check is green.

### Dependency updates (Dependabot)

[`.github/dependabot.yml`](./.github/dependabot.yml) checks every Monday at
09:00 IST and opens pull requests for:

| Ecosystem | What | Grouping |
| --- | --- | --- |
| `uv` | Python packages in `pyproject.toml` / `uv.lock` | Minor and patch bumps in one PR; each major bump separately |
| `github-actions` | Actions used by the workflows | All in one PR |
| `docker` | The `python:3.12-slim` base image | Newer Python versions are ignored; the floating `3.12-slim` tag already picks up 3.12 patch releases on every build |

Each update PR runs the full CI and merges like any other pull request; CD then
deploys it. Security fixes are opened immediately, outside the weekly schedule,
once **Settings → Code security → Dependabot security updates** is on.

### Changes go through pull requests

`main` is protected by the ruleset in
[`.github/rulesets/protect-main.json`](./.github/rulesets/protect-main.json):
no direct pushes, no force pushes, no deletion. Every change goes through a
pull request, and it can merge only when all six checks above pass on a branch
that is up to date with `main`. No reviewer approval is required (single
maintainer), and nobody can bypass the rule.

```powershell
git switch -c my-change
git commit -am "Describe the change"
git push -u origin my-change   # then open the pull request on GitHub
```

Merging the pull request pushes to `main`, which runs CI and then CD.

To apply the ruleset: repo **Settings → Rules → Rulesets → New ruleset →
Import a ruleset** → choose `protect-main.json` → **Create**. The LLM golden evaluation
is not part of CI, because it spends the daily model budget; run it by hand (see
[Evaluation and drift](#evaluation-and-drift)).

Run the same pytest locally:

```powershell
uv run pytest --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=70
```

## Docker

```powershell
docker build -t resume-portfolio .
docker run --rm -p 8000:8000 --env-file .env `
  -e DATABASE_URL=postgresql://resume:resume@host.docker.internal:5432/resume `
  resume-portfolio
```

## Checks

```powershell
uv run pytest
uv run ruff check .
uv run bandit -r app
```

Tests stub the model, database, S3 and memory probes. They need no credentials and
make no API calls.

## License, notice and privacy

- [`LICENSE`](./LICENSE): the **code** is MIT. The resume and other personal
  content are **all rights reserved** and may not be reused or used for AI
  training.
- [`NOTICE`](./NOTICE): third-party software and services used.
- [`PRIVACY.md`](./PRIVACY.md): what the site collects and for how long. Visitors
  see the same notice at `/privacy`. The footer links to it, and short notices sit
  under the chat box and the contact form.
- SEO: the home page has a descriptive title and meta description, a canonical
  URL, Open Graph tags, and `ProfilePage`/`Person` JSON-LD with LinkedIn and
  GitHub links, so search engines can show a rich result for the name.
- [Wiki](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/wiki): the source
  pages are in [`wiki/`](./wiki).
