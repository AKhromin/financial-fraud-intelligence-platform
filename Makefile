.DEFAULT_GOAL := help
.PHONY: help init env start build up migrate demo verify check plan sql logs down
.PHONY: download inspect ingest-sample ingest report check-data wp2

.PHONY: wp3 analytics features check-features benchmark
.PHONY: wp4 wp4-profile train
.PHONY: wp5 api replay check-replay
.PHONY: wp6 tracking register train-register approve promote rollback serve monitor
.PHONY: wp7 dashboard frontend check-dashboard
.PHONY: wp8 wp8-agent evaluate evaluate-agent agent-model check-backup

help:
	@echo "make wp8      Verify the stack and deterministic reports, then serve investigations"
	@echo "make wp8-agent  Also run local Qwen ranking and compare both methods (1.12 GB model)"
	@echo "make evaluate   Evaluate frozen reports without the PaySim database"
	@echo "make evaluate-agent  Compare both methods with the local model"
	@echo "make check-backup  Dump PostgreSQL and verify an isolated restore"
	@echo "make wp7      Check the replay and start the analyst dashboard"
	@echo "make dashboard  Start the API and dashboard without replaying payments"
	@echo "make frontend   Rebuild the dashboard for an already running API"
	@echo "make check-dashboard  Read-only checks via the dashboard proxy"
	@echo "make wp6      Check WP5, register its candidate and monitor delayed outcomes"
	@echo "make tracking Start the local MLflow server with isolated PostgreSQL metadata"
	@echo "make register Verify and register the pinned WP4 policy without deploying it"
	@echo "make train-register  Train and evaluate a new candidate with optional TRAIN_ARGS"
	@echo "make approve  Review a registered VERSION with a named REVIEWER"
	@echo "make promote  Deploy an approved VERSION with a named REVIEWER"
	@echo "make rollback Restore the previous approved deployment with a named REVIEWER"
	@echo "make serve    Restart the API with its approved deployment"
	@echo "make monitor  Report drift, service health and outcomes using MONITOR_ARGS"
	@echo "make wp5      Verify the stack, serve WP4, replay step 601 and check stored predictions"
	@echo "make api      Prepare the pinned model and serve the local research API"
	@echo "make replay   Resume the replay worker with optional REPLAY_ARGS"
	@echo "make check-replay  Compare the step 601 run with WP3 and WP4"
	@echo "make wp4      Run local checks, compare models and evaluate the frozen policy"
	@echo "make wp4-profile  Verify the snapshot and inspect chronological splits"
	@echo "make train    Run the full offline WP4 experiment without repeating checks"
	@echo "make wp3      Verify PaySim, run SQL reports, export features and benchmark"
	@echo "make analytics  Refresh hourly totals and run the SQL reports"
	@echo "make features   Write an immutable, versioned Parquet snapshot"
	@echo "make check-features  Recompute history from the CSV and compare with Parquet"
	@echo "make benchmark  Compare disposable PostgreSQL tables with DuckDB"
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
	docker compose exec -T postgres psql -X -U postgres -d ffip < docker/api-role.sql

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
	docker compose --profile jobs --profile agent down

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

# Run jobs as the caller so that bind-mounted research outputs are readable on Linux.
ANALYTICS_JOB = docker compose run --rm --user "$$(id -u):$$(id -g)" analytics

define run_reports
	$(PSQL_BATCH) < sql/analytics/refresh.sql
	$(PSQL_BATCH) < sql/analytics/transaction_statistics.sql
	$(PSQL_BATCH) < sql/analytics/time_profile.sql
	$(PSQL_BATCH) < sql/analytics/account_activity.sql
	$(PSQL_BATCH) < sql/analytics/counterparties.sql
	$(PSQL_BATCH) < sql/analytics/network_queries.sql
endef

analytics: migrate
	$(run_reports)

features: migrate
	mkdir -p data/processed artifacts/wp3
	$(ANALYTICS_JOB) export

benchmark: migrate
	mkdir -p data/processed artifacts/wp3
	$(ANALYTICS_JOB) benchmark

check-features:
	uv run --locked --no-editable python -m fraud_platform.analytics verify $(if $(FOLDER),--folder "$(FOLDER)")

# Keep the timed workload separate from validation, including under make -j.
wp3: verify
	$(PSQL_BATCH) < sql/ingestion/acceptance.sql
	$(run_reports)
	mkdir -p data/processed artifacts/wp3
	$(ANALYTICS_JOB) export
	@$(MAKE) check-features
	$(ANALYTICS_JOB) benchmark

# Training reads only the local CSV and WP3 Parquet snapshot. No live database.
ML = uv run --locked --no-editable python -m fraud_platform.ml

wp4-profile:
	$(ML) profile $(if $(FOLDER),--folder "$(FOLDER)")

train:
	$(ML) train $(if $(FOLDER),--folder "$(FOLDER)") $(ML_ARGS)

wp4: check
	@$(MAKE) train

AS_CALLER = docker compose run --rm --user "$$(id -u):$$(id -g)"

define start_api
	mkdir -p artifacts/wp5/replay artifacts/wp6/releases artifacts/wp6/monitoring
	$(AS_CALLER) prepare-api
	FFIP_RESEARCH_MODE=1 docker compose up --detach --no-deps --force-recreate --wait api
endef

api: migrate
	$(start_api)

replay:
	$(AS_CALLER) --no-deps replay $(REPLAY_ARGS)

check-replay:
	$(AS_CALLER) verify-replay

wp5: verify
	$(start_api)
	$(AS_CALLER) --no-deps replay --start-step 601 --end-step 601 --restart --transactions-per-second 0 --output artifacts/wp5/replay/acceptance
	@$(MAKE) check-replay

tracking: up
	docker compose exec -T postgres psql -X -U postgres -d ffip < docker/mlflow.sql
	docker compose up --build --detach --wait mlflow || { \
		docker compose logs --no-color --tail 80 mlflow; exit 1; \
	}

LIFECYCLE = $(AS_CALLER) --no-deps lifecycle
REVISION = FFIP_GIT_COMMIT="$$(git rev-parse HEAD)" FFIP_GIT_DIRTY="$$(test -z "$$(git status --porcelain)" && echo 0 || echo 1)"

register train-register: verify tracking
	mkdir -p artifacts/wp4 artifacts/wp6/releases
	$(REVISION) $(LIFECYCLE) register $(if $(filter train-register,$@),--train $(TRAIN_ARGS))

approve promote rollback: verify tracking
	@test -n "$(REVIEWER)" || { echo 'Specify REVIEWER for this action'; exit 1; }
	$(LIFECYCLE) $@ --actor "$(REVIEWER)" $(if $(filter-out rollback,$@),--version "$(VERSION)")
	$(if $(filter-out approve,$@),docker compose up --detach --no-deps --force-recreate --wait api)

serve: migrate
	docker compose up --detach --no-deps --force-recreate --wait api

monitor: migrate
	mkdir -p artifacts/wp6/monitoring
	$(LIFECYCLE) monitor $(MONITOR_ARGS)

# Never approve or promote as part of a validation run.
wp6: wp5 tracking
	mkdir -p artifacts/wp6/monitoring
	$(REVISION) $(LIFECYCLE) register
	$(LIFECYCLE) monitor --as-of 601 --verify-step-601
	$(LIFECYCLE) monitor --as-of 625 --verify-step-601

# The API was already started with the selected deployment or explicit research mode.
# Avoid recreating it with a different environment when building the web UI.
frontend:
	docker compose up --build --detach --no-deps --wait frontend || { \
		docker compose logs --no-color --tail 60 frontend; exit 1; \
	}
	@echo "Dashboard on http://127.0.0.1:$${FFIP_DASHBOARD_PORT:-3000}"

dashboard: api
	@$(MAKE) frontend

check-dashboard:
	python3 scripts/check_dashboard.py

wp7: wp5
	@$(MAKE) frontend
	@$(MAKE) check-dashboard

# The reviewed examples never enter the operational database.
agent-model: env
	python3 scripts/agent_model.py
	docker compose up --detach --wait analyst-model

define evaluate_reports
	mkdir -p artifacts/wp8/evaluation
	$(AS_CALLER) --no-deps evaluate $(if $(filter 1,$(FFIP_AGENT)),--agent)
endef

evaluate: build
	$(evaluate_reports)

evaluate-agent: agent-model
	@$(MAKE) evaluate FFIP_AGENT=1

wp8: wp7
	$(evaluate_reports)

wp8-agent: agent-model
	@$(MAKE) wp8 FFIP_AGENT=1

check-backup: migrate
	python3 scripts/recovery.py
