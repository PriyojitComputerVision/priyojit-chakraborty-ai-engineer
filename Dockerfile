FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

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

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY app ./app
RUN uv sync --frozen --no-dev

COPY prompts ./prompts
COPY static ./static
COPY templates ./templates
COPY Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf ./

# Run as an unprivileged user; it owns /app so admin PDF uploads can be written.
RUN useradd --create-home --uid 10001 app && chown -R app:app /app
USER app

# The port comes from $PORT (Render sets it; defaults to 8000 elsewhere).
ENV PORT=8000
EXPOSE 8000

CMD ["resume", "--host", "0.0.0.0", "--no-browser"]
