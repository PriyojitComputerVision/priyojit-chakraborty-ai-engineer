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

Optional: `DB_REFRESH_AT_BYTES` (default `400000000`, 0.4 GB) and
`DB_REFRESH_KEEP_DAYS` (default `30`) control when old logs are pruned to keep
the database under Neon's free 0.5 GB (see [Admin panel](Admin-Panel)).

## Visitor locations

Start-up imports the DB-IP city data into the database by itself when none is
loaded or it is older than `GEOIP_REFRESH_AFTER_DAYS` (35; the other location
settings are in `.env.example`) (about 85 MB to download, a few minutes, about
0.1 GB in Postgres). With the shared Neon database it is usually already there.
To import by hand, for example into a local Docker database:

```powershell
uv run python -m app.geoip import
```

Locally every visit shows as "unknown": `127.0.0.1` is not a public address.

## Checks

```powershell
uv run ruff check .
uv run bandit -r app -ll
uv run pytest --cov=app --cov-fail-under=70   # warnings fail the run
uv run python -m scripts.evaluate_admin
```

`ruff check` (configured in `pyproject.toml`) enforces, besides its defaults:

| Rule | Limit | Fix |
| --- | --- | --- |
| E501 | Lines of at most 79 characters (PEP 8) | `uv run ruff format .` wraps code; split long strings and comments by hand |
| W | No trailing whitespace, no blank lines with spaces, a final newline | `uv run ruff check --fix .` |
| C901 | Cyclomatic complexity of at most 10 per function in `app/` and `scripts/` (tests are exempt: their inline fakes count toward the test) | Split the function into named steps |

To see every function's complexity grade (radon's A is 1–5, B 6–10):

```powershell
uvx --from radon radon cc -s app scripts
```
