FROM python:3.12-slim

# Pinned (not :latest) so a new uv release doesn't invalidate every cached layer.
COPY --from=ghcr.io/astral-sh/uv:0.12.4 /uv /uvx /bin/

# Memory on the 512 MB Render free tier (glibc allocator settings):
# - MALLOC_ARENA_MAX=2: one memory arena per thread (up to 8 per CPU) fragments
#   badly in threaded Python servers; two shared arenas keep RSS much lower.
# - MALLOC_TRIM_THRESHOLD_: hand freed memory back to the OS sooner after a
#   burst (PDF re-index, agent runs) instead of holding the peak forever.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072 \
    PATH="/app/.venv/bin:$PATH"

# Unprivileged user. Only /app itself and the resume PDF belong to it: admin
# uploads write a temporary file, a backup and the new PDF next to the old one.
# The virtualenv and code stay root-owned (read-only for the app), and nothing
# is chown -R'd, which would copy the whole virtualenv into another layer.
RUN useradd --create-home --uid 10001 app \
    && mkdir /app && chown app:app /app
WORKDIR /app

# Layer order = cache order. Dependencies change rarely, so they are installed
# from the lockfile alone first; a code change then rebuilds only the cheap
# layers below instead of reinstalling every package.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

COPY prompts ./prompts
COPY static ./static
COPY templates ./templates
COPY --chown=app:app Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf ./

USER app

# The port comes from $PORT (Render sets it; defaults to 8000 elsewhere).
ENV PORT=8000
EXPOSE 8000

CMD ["resume", "--host", "0.0.0.0", "--no-browser"]
