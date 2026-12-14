# Local setup

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), and a PostgreSQL database
with pgvector. The simplest is the same Neon database the live site uses: no
Docker needed.

```powershell
uv sync
copy .env.example .env      # fill in keys; never commit .env
uv run python -m scripts.set_admin_password --username you@example.com
# put the resume PDF in this folder first: it's not in git (public repo; *.pdf is ignored)
uv run python -m app.ingest  # index the resume (add --skip-upload to skip storage)
uv run resume                # opens http://127.0.0.1:8000
```

With Neon, the index is already built, so start-up keeps it (start-up only
builds an empty index; set `AUTO_REINDEX=false` to skip even that check).
Uploading a resume in `/admin` is what rebuilds it. Questions asked locally share Neon's semantic cache with the
live site.

Optional local PostgreSQL with Docker (run `app.ingest` against it once):

```powershell
docker run -d --name resume-postgres `
  -e POSTGRES_DB=resume -e POSTGRES_USER=resume -e POSTGRES_PASSWORD=resume `
  -p 5432:5432 pgvector/pgvector:pg16
```

Then set `DATABASE_URL` in `.env` to that database: host `localhost`, port
5432, database, user and password all `resume`.

## Minimum `.env`

| Setting | Why |
| --- | --- |
| `DATABASE_URL` | Postgres with pgvector |
| `OPENROUTER_API_KEY_1`, `_2`, `_3` | Key pool for chat and embeddings (requests go to the key with the most left) |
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
