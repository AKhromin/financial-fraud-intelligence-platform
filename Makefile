.DEFAULT_GOAL := help
.PHONY: help init env start build up migrate demo verify check plan sql logs down

help:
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
	docker compose down
