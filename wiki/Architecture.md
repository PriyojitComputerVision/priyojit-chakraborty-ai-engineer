# Architecture

Static image: [architecture.png](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/docs/images/architecture.png)
([SVG](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/docs/images/architecture.svg)).
The full write-up is [ARCHITECTURE.md](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/blob/main/ARCHITECTURE.md);
the diagram's source is `docs/architecture.mmd`.

![Architecture diagram](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/docs/images/architecture.png)

```mermaid
flowchart TD
    %% ---------- Delivery ----------
    subgraph DEV["Build and deploy"]
        direction LR
        GIT["Pull request merged into main<br/>(direct pushes blocked)"] --> CI["GitHub Actions CI<br/>ruff · bandit · pytest<br/>admin eval · Docker smoke"]
        CI -- "green" --> CD["GitHub Actions CD<br/>Render deploy hook (ref = sha)<br/>wait for /api/health commit"]
        CD --> RENDER_BUILD["Render builds Dockerfile"]
        WAKE_GH["keep-awake.yml<br/>backup ping every 5 min"]
    end

    %% ---------- Edge ----------
    V(["Visitor browser"]) -- "HTTPS / WSS" --> EDGE
    A(["Admin browser"]) -- "HTTPS" --> EDGE
    RENDER_BUILD -.-> EDGE
    WAKE_GH -. "/api/health" .-> EDGE

    subgraph APP["Render web service · FastAPI · 1 worker · 512 MB"]
        EDGE["Middleware<br/>AI-crawler / scraper 403<br/>memory check → 429 + Retry-After<br/>body size cap → 413 · upload without length → 411<br/>security headers on every response, refusals too<br/>(CSP · HSTS · X-Frame-Options · nosniff)<br/>X-Robots-Tag · CORS"]
        EDGE --> PAGES["/ · /privacy · robots.txt<br/>sitemap.xml · security.txt"]
        EDGE --> PDF["/api/resume/download?from=…<br/>presigned URL or local PDF<br/>counted by source"]
        EDGE --> COUNT["/api/session → visit (Tilly)<br/>/api/visitors → public count<br/>/api/clicks → profile link clicks"]
        EDGE --> ADMIN["/admin<br/>RBAC/ABAC · CSRF<br/>Admin agent · Bruno"]
        EDGE --> WS["/api/chat/stream"]
        EDGE --> CERTS["/api/certificates · icons<br/>brand logo by name/issuer<br/>(Gemini, Claude, OpenAI…)<br/>SSRF-safe proxy"]
        WAKE["Keep-awake task<br/>pings its own public URL<br/>every 10 min (Render sleeps at 15)"] -. "/api/health" .-> EDGE

        WS --> GATE{"Updating? Daily calls left?<br/>(150/150: not even one)<br/>Overloaded? Session used up?"}
        GATE -- "blocked" --> MSG["Friendly message<br/>(not counted)"]
        GATE -- "ok" --> PRE["Pre-guardrails<br/>redact PII/cards · block jailbreak & SQLi"]
        PRE --> Q[["FIFO queue chat.requests (postman)<br/>per-session order · offsets · backpressure<br/>dead letters after 2 tries / 5 min"]]
        Q --> SOCIAL{"Greeting or<br/>personal topic?"}
        SOCIAL -- "yes" --> FIXED["Social reply / 'Priyojit is the right person'"]
        SOCIAL -- "no" --> FAQ{"Stored answer?<br/>resume FAQs (cited)<br/>profile notes (P#)"}
        FAQ -- "yes" --> STREAM
        FAQ -- "no" --> SCOPE{"Scope gate<br/>similarity ≥ 0.12?"}
        SCOPE -- "no" --> REFUSE["Out-of-scope refusal"]
        SCOPE -- "yes" --> CACHE{"TTL cache /<br/>semantic cache hit?"}
        CACHE -- "hit" --> STREAM
        CACHE -- "miss" --> AGENT["LangChain agent<br/>prompt + stored answers<br/>summarization · PII · call limits"]
        AGENT -- "tool: search_resume<br/>(RBAC/ABAC)" --> HYBRID["Hybrid retrieval<br/>pgvector cosine + full text → RRF<br/>poisoning sanitizer"]
        HYBRID --> AGENT
        AGENT --> POST["Post-guardrails<br/>prompt-leak block · citation check"]
        POST --> STREAM["Stream tokens + thought steps<br/>to the browser"]
        STREAM --> V

        ADMIN --> GLANCE["Today at a glance<br/>LLM calls (traffic light) · visitors<br/>PDF downloads · link clicks<br/>website vs chatbot"]
        ADMIN --> UPLOAD["Upload PDF → atomic swap<br/>→ background re-index → rollback on failure"]
        ADMIN --> REVIEW["Messages · visitor chats<br/>certificate approval"]
    end

    %% ---------- External services ----------
    subgraph EXT["Managed services"]
        OR["OpenRouter<br/>LLM + embeddings · 3-key pool<br/>50/day and 20/min per key<br/>(requests wait for a free slot)"]
        PG[("Neon Postgres<br/>chunks + vectors · semantic cache<br/>per-key daily usage · contacts · chats<br/>certificates · audit<br/>site_visitors · link_clicks<br/>answer_feedback · geo_ip_blocks<br/>db_refreshes")]
        S3[("Neon storage (S3 API)<br/>resume PDF + SHA-256")]
    end

    SCOPE -. "embed question" .-> OR
    AGENT -. "chat completion" .-> OR
    HYBRID -.-> PG
    CACHE -.-> PG
    COUNT -.-> PG
    PDF -.-> PG
    GLANCE -.-> PG
    REVIEW -.-> PG
    CERTS -.-> PG
    UPLOAD -.-> S3
    UPLOAD -.-> PG
    PDF -.-> S3

    %% ---------- Offline quality loop ----------
    subgraph EVAL["Evaluation and drift (offline)"]
        GOLD["Golden datasets<br/>resume answers + stored notes<br/>LLM judge 1–10, pass ≥ 8<br/>Precision@5 · Recall@5 · MRR"] --> DRIFT{"check_drift"}
        DRIFT --> VERDICT["NO DRIFT / EMBEDDING / DATA / MODEL drift<br/>exit code 0 / 4 / 8 / 16"]
    end
    PG -.-> DRIFT
    OR -.-> GOLD
```

## Components

| Module | Role |
| --- | --- |
| `app/main.py` | Routes, middleware, chat flow, WebSocket streaming |
| `app/agent.py` | Async LangChain agent and `search_resume` tool; middleware: summarization (20k tokens, keep 10, resume-only prompt), PII, call limits, model retries |
| `app/resilience.py` | Which errors are transient; tenacity retry policies; `ModelRetryMiddleware` |
| `app/call_tally.py` | Counts each answer's LLM requests by kind (embedding, model, summary, revision, retry, key switch) |
| `app/key_pool.py` | Three OpenRouter keys: picks the one with most left, keeps each under 20 requests a minute (requests wait for a free slot), rotates on 429, persists counts |
| `app/usage_store.py` | `openrouter_key_usage` table: requests per key per UTC day |
| `app/retrieval.py` | Hybrid search (pgvector cosine + full text, RRF, top 8 passages), semantic cache |
| `app/index_sync.py` | Chunking (1,200 characters, 200 overlap) and re-indexing on a resume upload, or at startup only when the index is empty |
| `app/message_queue.py` | FIFO broker: one queue, N consumers, per-session order, offsets, backpressure, dead-letter queue |
| `app/guardrails.py` | Pre-, retrieval- and post-guardrails |
| `app/sql_guard.py` | sqlglot AST check on every SQL statement |
| `app/access_control.py` | RBAC/ABAC at the tool and admin level |
| `app/index_sync.py` | Keep existing chunks at startup; rebuild on a resume upload or when the index is empty |
| `app/storage.py` | Presigned URLs, local fallback, PDF restore after restarts |
| `app/admin.py` | Admin panel: today's LLM calls (traffic light), visitors, resume downloads and profile link clicks (website vs chatbot), answer feedback, LangSmith tracing (status + newest traces, via `app/langsmith_view.py`), and `GET /admin/live` for the auto-refresh |
| `app/stop_page.py` | The **Page not found** (404, any unknown page opened in a browser) and **Not allowed** (403, `/admin` opened without a valid sign-in) pages |
| `app/visitors.py` | Tilly the visitor counter: `site_visitors` table, one hashed visitor ID per IST day, bots skipped; the total is public (band under the hero, footer, family dialog) |
| `app/geoip.py` | Visitor places: imports DB-IP "IP to City Lite" (CC BY 4.0) into `geo_places` / `geo_ip_blocks` (512 ranges per row, binary search inside), reloads it when older than `GEOIP_REFRESH_AFTER_DAYS` (checked every `GEOIP_CHECK_HOURS`, or by the admin's button), looks up a visitor's city, honours GPC / DNT; `python -m app.geoip import` |
| `app/db_refresh.py` | Watches the database size; at `DB_REFRESH_AT_BYTES` (0.4 GB) prunes logs older than `DB_REFRESH_KEEP_DAYS`, runs `VACUUM FULL`, records it in `db_refreshes` for the admin note |
| `app/reports_export.py` | The admin's one-file Excel report (`/admin/reports.xlsx`, openpyxl), with formula-injection escaping |
| `app/link_clicks.py` | Resume PDF downloads (any URL, by `?from=` tag or referring site) and LinkedIn/GitHub/email/phone and pentest-agent PyPI/pepy.tech clicks (`POST /api/clicks`) in `link_clicks`, split into website and chatbot; admin only |
| `app/feedback.py` | Thumbs up/down: answer ids issued per answer (6 h, same session only), the required reason for a thumbs down, and the `answer_feedback` table (question as typed and redacted, even when blocked; newest 1000 kept) |
| `app/admin_markdown.py` | Safe Markdown for answers on the admin panel (escape first, then a fixed subset) |
| `scripts/theme_tokens.py` | Light and dark view: turns every colour in `styles.css`, `admin.css` and `viewer.css` into a variable, with the dark value as designed and a light value (lightness flipped, hue kept); drawings and logos keep their colours. `static/text-prefs.js` applies the visitor's choice (or the device's) before the page draws; the header's sun/moon button switches it. `--check` runs in the tests |
| `app/faq.py` | Stored answers: resume FAQs (cited) and profile notes Priyojit shared (`[P#]`), including LLM serving, fine-tuning and MLOps, model internals (Transformers, quantization, rankers, LoRA, SFT/PPO/RLHF), cloud messaging and security, system design, customer engagement and pentest-agent (his open-source scanner agent, OWASP ASVS 5.0); also appended to the agent's prompt |
| `app/certificates.py` | Pydantic v2 extraction, approval, safe icon proxy |
| `app/usage.py` | Daily budget (UTC day), provider-exhausted state |
| `app/load_shedding.py` | Memory-aware HTTP 429 |
| `app/crawl_protection.py` | robots.txt, sitemap, X-Robots-Tag, bot blocking |
| `app/drift.py` | Embedding, data and model drift checks and verdict |
| `static/app.js` | The page: chat over WebSocket, the cartoon agents, read-aloud, voice input (browser speech recognition, English only, Echo), zoom (Max, Mini) and font styles (Stella) |
| `static/admin-agent.js` | The Admin agent and Bruno on the admin pages: sign-in door, welcome banner, one act per admin action |
| `static/vendor/pdfjs/` | Mozilla's pdf.js (third-party, unchanged), which draws the resume in the viewer. Kept under `vendor/` so code scanners skip it |
| `static/text-prefs.js` | Applies the visitor's saved font style and page size on the privacy, viewer and updating pages, before they draw |

## Data stores

| Store | Holds | Survives restarts |
| --- | --- | --- |
| Neon Postgres | Resume chunks + vectors, semantic cache, per-key daily usage (`openrouter_key_usage`), visitor count and place (`site_visitors`), IP location data (`geo_places`, `geo_ip_blocks`, `geo_import`), database refreshes (`db_refreshes`), resume downloads and link clicks (`link_clicks`), answer feedback (`answer_feedback`), chat history (latest 60 conversations), contacts, certificates, audit events | Yes |
| Neon storage | The current resume PDF (with its SHA-256) | Yes |
| Process memory | Conversations (LRU, max 200), TTL caches, chat queue | No |
| Container disk | The resume PDF, downloaded from storage on start (not in git or the image) | No |

## Request flow for one question

0. A spoken question is turned into text in the browser (its own speech
   recognition) and lands in the input box for the visitor to check and send
   (Enter, also while still speaking, or the Send button; never on its own);
   from here on it is an ordinary typed question. The server never receives
   audio.
1. The WebSocket accepts a question and checks the update, daily-limit and memory
   states. A refusal at this point costs the visitor nothing.
2. One of the session's 10 questions is reserved (given back if the question is refused), and the input is screened.
3. The question is produced to the FIFO queue `chat.requests`, and the visitor
   sees their position (the postman). A question that fails twice or waits more
   than 5 minutes is dead-lettered and the visitor gets an apology (not counted).
4. A consumer runs the scope gate, then the caches. If both miss, the
   agent streams tokens and thought-process steps back to the visitor.
5. Citations are verified, the answer is cached, and an audit event is written
   (it never contains the question or answer text).
