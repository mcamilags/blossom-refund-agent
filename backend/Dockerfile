# The API. Built from the repo root, because it needs pyproject.toml, uv.lock and alembic.ini.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1

# Dependencies first, in their own layer: code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

COPY alembic.ini ./
COPY backend ./backend
RUN uv sync --locked

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# Migrations and seed are safe to repeat, so every start brings the database up to date.
# The API is only reachable through nginx, so it trusts nginx's X-Forwarded-For for the client IP.
CMD ["sh", "-c", "alembic upgrade head && python -m db.seed && exec uvicorn api.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
