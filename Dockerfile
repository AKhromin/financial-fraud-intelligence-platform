# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM python:3.12-slim-bookworm AS tracking
RUN pip install --no-cache-dir mlflow==3.18.1 psycopg2-binary==2.9.11 \
    && mkdir -p /srv/mlflow/artifacts && chown -R 10001:10001 /srv/mlflow
WORKDIR /srv/mlflow
ENV HOME=/srv/mlflow MLFLOW_DISABLE_TELEMETRY=true
USER 10001:10001
ENTRYPOINT ["mlflow", "server"]

FROM python:3.12-slim-bookworm AS python
WORKDIR /app
# OpenMP runtime for the native CPU boosters on both amd64 and arm64.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable
COPY alembic.ini ./
COPY migrations/ migrations/

# Dev tools live only in the checks image. Both stages use the same lock.
FROM build AS checks
RUN uv sync --locked --no-editable
COPY sql/analytics/ sql/analytics/
COPY tests/ tests/
COPY docs/benchmarks/wp8-cases.json docs/benchmarks/
COPY scripts/ scripts/
ENV RUFF_CACHE_DIR=/tmp/ruff MYPY_CACHE_DIR=/tmp/mypy COVERAGE_FILE=/tmp/.coverage
USER 10001:10001
CMD ["sh", "-c", "alembic upgrade head && alembic current --check-heads && ruff check . && ruff format --check . && mypy && coverage run --source=fraud_platform -m pytest -p no:cacheprovider && coverage report --precision=2 --show-missing"]

FROM python AS worker
COPY --from=build /app/.venv/ .venv/
COPY --from=build /app/migrations/ migrations/
COPY --from=build /app/alembic.ini ./
COPY --from=build /app/uv.lock ./
USER 10001:10001
CMD ["python", "-m", "fraud_platform.demo"]
