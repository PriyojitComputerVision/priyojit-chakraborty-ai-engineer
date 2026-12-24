# Architecture

How Priyojit Chakraborty's AI resume website fits together: a FastAPI service on
Render that serves the portfolio, answers questions about the resume with a
retrieval-augmented agent, counts visitors, resume downloads and profile link
clicks, and gives the owner an admin panel.

[![Architecture diagram](docs/images/architecture.png)](docs/images/architecture.svg)

The diagram's source is [`docs/architecture.mmd`](docs/architecture.mmd) (Mermaid).
The images in [`docs/images/`](docs/images/) are rendered from it; re-render them
whenever the source changes. The same diagram, rendered by GitHub, is in the
[README](README.md#architecture).

## At a glance

| Layer | What runs there |
| --- | --- |
| Browser | The page (`templates/index.html`, `static/app.js`, `static/styles.css`): chat over WebSocket, voice input, the agent family, the visitor counter, and click reporting for profile links |
| Edge middleware | AI-crawler and scraper blocking, memory-aware load shedding (HTTP 429), request-size caps (HTTP 413, before the body is read), security headers on every response including refusals (CSP, HSTS, `X-Frame-Options`, `nosniff`), `Cache-Control: private` on any response that sets a cookie, CORS, `X-Robots-Tag` |
| FastAPI app (`app/main.py`) | Pages, the resume PDF, the chat stream, counters, and the admin panel (`app/admin.py`) |
| Agent | LangChain agent (`app/agent.py`) with one tool, `search_resume`, over hybrid retrieval (`app/retrieval.py`) |
| Managed services | OpenRouter (LLM and embeddings, three-key pool), Neon Postgres (pgvector and app tables), Neon storage (S3 API) for the PDF |
| Delivery | Pull request → GitHub Actions CI (ruff, bandit, pytest, admin eval, Docker smoke) → CD (Render deploy hook, waits for `/api/health` to report the commit) |

## Answering a question

1. The browser sends the question over `/api/chat/stream` (typed, or spoken and
   turned into text by the browser; the server never receives audio).
2. Gates: resume updating, daily OpenRouter budget, memory, and the session's
   question allowance. A refusal here costs the visitor nothing.
3. Pre-guardrails redact personal data and block jailbreaks and SQL injection.
4. The question joins the FIFO queue `chat.requests` (Percy the postman):
   per-session order, backpressure, and a dead-letter queue after two failures or
   five minutes.
5. Greetings and personal topics get fixed replies. Questions about the
   assistant or the site (its tools, model, prompt, code, signing in or the
   admin lock) get the out-of-scope reply without a search.
6. **Stored answers** (`app/faq.py`): resume FAQs answer with citations to their
   pages; **profile notes** Priyojit shared beyond the resume answer with `[P#]`
   markers and no model call. Notes cover leadership, domains, Microsoft Foundry,
   RAG evaluation, model internals (Transformers, quantization, rankers, LoRA
   bias and scaling, SFT, PPO, RLHF), LLM serving, fine-tuning and MLOps (vLLM,
   SGLang, LoRA, QLoRA, KV caching, GPU choice, A100s on Kubernetes), cloud
   messaging and security (SQS, Azure Service Bus, Pub/Sub, Kafka, Key Vault,
   KMS, IAM, CDN), system design, customer engagement and satisfaction, and AI
   safety and data quality (sandboxed code interpreters, malicious content and
   duplicate detection), Databricks (Unity Catalog models and Volumes, Jobs,
   Delta tables, ai_parse_document, ai_query, Vector Search, Lakebase, a durable
   agent server) and knowledge graphs (GraphDB, Neo4j, ontology-based graph creation,
   GraphRAG, Text2Cypher, Text2SQL), spec-driven development with coding agents,
   and data engineering (dbt models built by agents with a human in the loop,
   data contracts, ClickHouse backpressure). Skill notes match only questions about Priyojit: a
   general lesson ("what is Kafka?") stays out of scope.
7. Scope gate (embedding similarity), then the exact-repeat and semantic caches.
   If the embedding service is down, both are skipped and the search returns the
   whole resume (all 4 chunks, in order, cached in memory until embeddings work
   again; the embedding service is skipped for 5 minutes after a failure).
   If the main chat model is down, OpenRouter answers with the backup models
   (`OPENROUTER_FALLBACK_MODELS`).
8. On a miss, the agent searches the resume (RBAC/ABAC-checked tool), writes the
   answer, and post-guardrails block prompt leaks and verify every citation. The
   agent's prompt also carries the stored answers, so it can combine them.
9. Tokens and thought-process steps stream back; the answer is cached and an audit
   event written (without the question or answer text).

## Counting (first-party, no personal data)

| What | How | Where | Who sees it |
| --- | --- | --- | --- |
| Visitors | `/api/session` (called by the page) records one SHA-256 digest of a random session visitor ID per IST day; bots skipped | `site_visitors` | Everyone: a band under the hero with Tilly, the footer, the family dialog (`/api/visitors`); today's figure on the admin panel |
| Resume PDF downloads | Every link goes through `/api/resume/download`. The site's links carry `?from=` (header, hero, chat window, chat answer, copied answer, saved chat PDF, PDF viewer); other downloads are labelled by the referring site, *this site*, or *direct* | `link_clicks` (target `resume_pdf`) | Admin only, split into website and chatbot |
| Answer feedback | 👍 / 👎 under every answer; a 👎 needs a reason (Felix and Fern, the feedback agents). `POST /api/feedback` (same-origin) sends only a random `answer_id` the server issued for this session's answer | `answer_feedback`: rating, comment, the question as typed and as redacted (kept even when blocked), the answer, outcome, block reasons, hashed session; newest 1000 kept | Admin only |
| Profile link clicks | The page reports clicks on the LinkedIn, GitHub, email and phone links to `POST /api/clicks` (same-origin, `keepalive`), with the place; counted once per browser, link, place (website or chatbot) and day | `link_clicks` | Admin only, split into website and chatbot |

Only labels, days and times are stored: no IP address, user agent, visitor ID,
email address or phone number. Recording happens after the response, and a
database problem never blocks a page, a download or a link.

## Admin panel

`/admin` is protected by a PBKDF2 password, a signed session, CSRF tokens and
RBAC/ABAC policies (`app/access_control.py`). The **Admin agent** greets the owner,
calls **Bruno the bouncer** after a wrong password, and acts out each admin task.
*Today at a glance* refreshes every 15 seconds: LLM calls with a traffic light
(its own `admin:view_llm_usage` grant), visitors, resume downloads and profile
link clicks. Other sections: answer feedback, visitor chats (latest 60
conversations; older ones deleted on every write), contact messages, resume
upload (atomic swap, background re-index, rollback on failure) and certificate
approval. Every section refreshes on its own (⟳ icon): feedback, messages, resume
and certificates from `GET /admin/live`, its own `admin:live_refresh` RBAC + ABAC
grant, with each section re-checked against its own policy. Long lists scroll
inside their card, and answers render as safe Markdown (`app/admin_markdown.py`).

## Data stores

| Store | Holds | Survives restarts |
| --- | --- | --- |
| Neon Postgres | Resume chunks and vectors, semantic cache, per-key daily usage, contacts, chat transcripts, certificates, audit events, `site_visitors`, `link_clicks`, `answer_feedback` | Yes |
| Neon storage | The current resume PDF and its SHA-256 | Yes |
| Process memory | Conversations (LRU), TTL caches, the chat queue, answers open for a vote (6 h) | No |
| Container disk | The resume PDF, downloaded from storage on start | No |

Every SQL statement passes an AST check (`app/sql_guard.py`): requests may only
read and write the app's own tables, and schema changes happen only during
maintenance.

## Quality loop (offline)

`scripts/evaluate_golden.py` runs the golden dataset (`eval/golden_dataset.jsonl`)
through the real pipeline: behaviour, required and forbidden terms, citations,
retrieval Precision@K, Recall@K and MRR, and an LLM judge (pass at 8 of 10).
Stored-note items are answered from their stored text, so they cost no model
calls. `scripts/check_drift.py` compares runs and reports embedding, data or
model drift. `eval/admin_golden_dataset.jsonl` covers sign-in, policies, uploads,
routes and the SQL guard.

## More detail

- [README](README.md): setup, limits, guardrails, deployment and checks.
- [PRIVACY.md](PRIVACY.md): what is collected and for how long.
- [Wiki](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/wiki):
  architecture, assistant behaviour, admin panel, security and operations.
