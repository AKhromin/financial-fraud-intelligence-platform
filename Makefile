.DEFAULT_GOAL := help
.PHONY: help init env start build up migrate demo verify check plan sql logs down
.PHONY: download inspect ingest-sample ingest report check-data wp2

help:
	@echo "make wp2      Prepare PaySim, verify the sample and load the full release"
	@echo "make inspect  Validate the local CSV without PostgreSQL"
	@echo "make check-data  Check the full database against the CSV profile"
	@echo "make report   Reconcile staged transactions and labels in PostgreSQL"
	@echo "make start    Initialise local Git and run the complete Compose check"
	@echo "make verify   Build, migrate, run the sample and test against PostgreSQL"
	@echo "make check    Run Python lint, formatting, typing and unit tests without Docker"
	@echo "make plan     Preview PostgreSQL migration SQL without a database"
	@echo "make sql      Open psql inside the running database"
	@echo "make down     Stop the project and retain the database volume"

init:
	@test -e .git || git init -b main

env:
	@python3 scripts/create_env.py

start: init
	@$(MAKE) verify

build: env
	docker compose --profile jobs config --quiet
	docker compose --profile jobs build worker checks

up: env
	docker compose up --detach --wait postgres

migrate: build up
	docker compose run --rm worker alembic upgrade head
	docker compose run --rm worker alembic current --check-heads

demo: migrate
	docker compose run --rm worker

verify: demo
	docker compose run --rm checks

check:
	uv sync --locked --no-editable
	uv run --no-sync ruff check .
	uv run --no-sync ruff format --check .
	uv run --no-sync mypy
	uv run --no-sync pytest -m "not integration"

plan:
	@uv run --locked --no-editable alembic upgrade head --sql

sql:
	docker compose exec postgres sh -c 'PGPASSWORD="$$FFIP_DB_PASSWORD" exec psql -X -h 127.0.0.1 -U ffip_owner -d ffip'

logs:
	docker compose logs --tail 80 postgres

down:
	docker compose --profile jobs down

PAYSIM = uv run --locked --no-editable python -m fraud_platform.ingestion
PSQL_BATCH = docker compose exec -T postgres sh -c 'PGPASSWORD="$$FFIP_DB_PASSWORD" exec psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -U ffip_owner -d ffip'
# All payments in simulation hour 1 of the documented release.
SAMPLE_ROWS = 2708

download:
	$(PAYSIM) download $(if $(INPUT),--input "$(INPUT)")

inspect: download
	$(PAYSIM) inspect --expect-full

ingest-sample: migrate
	docker compose run --rm ingestion --limit $(SAMPLE_ROWS)

ingest: migrate
	docker compose run --rm ingestion --expect-full

report:
	$(PSQL_BATCH) < sql/ingestion/verify.sql

check-data:
	$(PSQL_BATCH) < sql/ingestion/acceptance.sql

# Preflight the whole local file before committing a prefix into a fresh database.
wp2: inspect
	@$(MAKE) verify
	docker compose run --rm ingestion --limit $(SAMPLE_ROWS)
	docker compose run --rm ingestion --limit $(SAMPLE_ROWS) --expect-repeat
	docker compose run --rm ingestion --expect-full
	@$(MAKE) report
	@$(MAKE) check-data
