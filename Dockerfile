FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY app ./app
RUN uv sync --frozen --no-dev

COPY prompts ./prompts
COPY static ./static
COPY templates ./templates
COPY Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf ./

EXPOSE 8000

CMD ["resume", "--host", "0.0.0.0", "--port", "8000", "--no-browser"]
