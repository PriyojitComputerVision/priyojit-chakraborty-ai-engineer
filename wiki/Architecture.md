# Architecture

Static image: [architecture.svg](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/docs/images/architecture.svg)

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

## Components

| Module | Role |
| --- | --- |
| `app/main.py` | Routes, middleware, chat flow, WebSocket streaming |
| `app/agent.py` | LangChain agent, middleware (summarization, PII, call limits) |
| `app/retrieval.py` | Hybrid search (pgvector cosine + full text, RRF), semantic cache |
| `app/message_queue.py` | Kafka-style broker: topic, partitions keyed by session, offsets, backpressure |
| `app/guardrails.py` | Pre-, retrieval- and post-guardrails |
| `app/sql_guard.py` | sqlglot AST check on every SQL statement |
| `app/access_control.py` | RBAC/ABAC at the tool and admin level |
| `app/index_sync.py` | Re-index when the PDF's SHA-256 changes |
| `app/storage.py` | Presigned URLs, local fallback, PDF restore after restarts |
| `app/admin.py` | Admin panel |
| `app/certificates.py` | Pydantic v2 extraction, approval, safe icon proxy |
| `app/usage.py` | Daily budget in IST, provider-exhausted state |
| `app/load_shedding.py` | Memory-aware HTTP 429 |
| `app/crawl_protection.py` | robots.txt, sitemap, X-Robots-Tag, bot blocking |
| `app/drift.py` | Embedding, data and model drift checks and verdict |

## Data stores

| Store | Holds | Survives restarts |
| --- | --- | --- |
| Neon Postgres | Resume chunks + vectors, semantic cache, daily counter, contacts, certificates, audit events | Yes |
| Neon storage | The current resume PDF (with its SHA-256) | Yes |
| Process memory | Conversations (LRU, max 200), TTL caches, chat queue | No |
| Container disk | Bundled PDF (replaced from storage on start if newer) | No |

## Request flow for one question

1. The WebSocket accepts a question and checks the update, daily-limit and memory
   states. A refusal at this point costs the visitor nothing.
2. One of the session's 10 questions is reserved (given back if the question is refused), and the input is screened.
3. The question is produced to `chat.requests`, and the visitor sees their
   position in the queue.
4. The partition consumer runs the scope gate, then the caches. If both miss, the
   agent streams tokens and thought-process steps back to the visitor.
5. Citations are verified, the answer is cached, and an audit event is written
   (it never contains the question or answer text).
