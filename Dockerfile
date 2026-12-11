FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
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
