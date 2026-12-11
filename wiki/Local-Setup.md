# Local setup

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), and a PostgreSQL database
with pgvector (local Docker or Neon).

```powershell
uv sync
copy .env.example .env      # fill in keys; never commit .env
uv run python -m scripts.set_admin_password --username you@example.com
uv run python -m app.ingest  # index the resume (add --skip-upload to skip storage)
uv run resume                # opens http://127.0.0.1:8000
```

Local PostgreSQL with Docker:

```powershell
docker run -d --name resume-postgres `
  -e POSTGRES_DB=resume -e POSTGRES_USER=resume -e POSTGRES_PASSWORD=resume `
  -p 5432:5432 pgvector/pgvector:pg16
```

## Minimum `.env`

| Setting | Why |
| --- | --- |
| `DATABASE_URL` | Postgres with pgvector |
| `OPENROUTER_LLM_API_KEY`, `OPENROUTER_EMBEDDING_API_KEY` | Chat and embeddings |
| `SESSION_SECRET` | Stable signed sessions |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` | Admin panel (set by the script above) |

Storage is optional: without it, set `RESUME_PDF_DELIVERY=local`. For Neon
storage, set `AWS_ENDPOINT_URL_S3`, `S3_REGION=us-east-2`, `S3_BUCKET` and the
two keys. All settings are listed in `.env.example`.

## Checks

```powershell
uv run ruff check .
uv run bandit -r app -ll
uv run pytest --cov=app --cov-fail-under=70   # warnings fail the run
uv run python -m scripts.evaluate_admin
```
