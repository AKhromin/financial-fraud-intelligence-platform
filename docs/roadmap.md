# FFIP progress tracker

**WP1–WP8 verified locally · External deployment excluded**
Last local review · 15 December 2026

Each checkbox represents a deliverable. Acceptance of each work package requires its end-to-end checks. The tracker covers 47 deliverables. The optional local ranking model runs separately from the core scoring workflow.

## WP1 · Infrastructure

- [x] Initialise Git and publish the first infrastructure commit on GitHub.
- [x] Set up Python 3.12, the installable package and a checked `uv.lock`.
- [x] Write the multi-stage Dockerfile for the worker and checks.
- [x] Configure PostgreSQL 17, private networking, local credentials, role setup, a health check and persistent storage.
- [x] Configure Alembic and the reversible six-schema migration.
- [x] Add pytest, Ruff, mypy and a GitHub Actions workflow.

**WP1 verified in GitHub Actions.** The initial infrastructure commit `ae229e2` passed the Compose workflow on GitHub. See the [walkthrough](infrastructure.md) for the local setup and checks.

## WP2 · Database and ingestion

- [x] Record PaySim's source, checksum, data dictionary and validation rules.
- [x] Design the accounts, transactions, labels, staging and audit tables and their relationships.
- [x] Add versioned migrations with keys, checks and candidate indexes.
- [x] Stream validated rows with `COPY` and quarantine invalid records with reasons and run IDs.
- [x] Reconcile counts, confirm referential integrity and test repeat imports and failure recovery.
- [x] Load the full validated dataset and report actual counts, rejected rows and resource use.

See the [import guide](database.md) and [validation record](wp2-validation.md). The persistent Docker database and the embedded run both held 6,362,620 payments and 9,073,900 accounts with zero rejections. Repeating the sample inserted zero new payments.

## WP3 · SQL and analytics

- [x] Write exploratory queries and document findings about time, type and imbalance.
- [x] Build account activity summaries and point-in-time rolling windows.
- [x] Investigate counterparties and bounded historical networks with joins and recursive CTEs.
- [x] Verify hand-calculated fixtures and test invariance to current and future rows.
- [x] Produce reproducible feature snapshots and versioned Parquet exports.
- [x] Compare plans before and after indexing, storage costs and comparable DuckDB workloads.

[Feature guide](analytics.md) · [Validation record and benchmark](wp3-validation.md). The local Docker Compose run passed all 74 tests, the full export and CSV comparison, and both benchmark workloads at four sizes. With a fresh volume run `make wp2` first, then `make wp3`. Preserve the original CSV for the independent checks.

## WP4 · Machine learning

- [x] Inspect fraud prevalence by step and freeze chronological split boundaries.
- [x] Compare majority, rules and logistic regression baselines.
- [x] Train LightGBM and XGBoost with controlled class-weighting comparisons.
- [x] Measure the effects of behaviour, network and balance features.
- [x] Separate probability calibration from threshold optimisation using validation periods.
- [x] Evaluate a held-out period, report uncertainty and costs, explain predictions and write a model card.

[Training guide](machine-learning.md) · [Experimental results](wp4-validation.md) · [Model card](model-card.md). Two full offline runs produced identical predictions. The second passed 78 unit tests and an independent DuckDB check of the held-out metrics. The WP5 Compose run also passed the Docker build and the expanded PostgreSQL integration suite. This model is a research candidate only.

## WP5 · Backend and replay

- [x] Build FastAPI validation, readiness, error responses and pooled database access.
- [x] Restrict online history to completed steps and exclude outcomes and labels from inputs.
- [x] Store calibrated probabilities, risk scores, model versions and feature snapshots.
- [x] Store rule evidence separately and create reviewable alerts atomically.
- [x] Replay transactions with rate controls, checkpoints and idempotent retries.
- [x] Run the end-to-end MVP in Compose and measure throughput and latency.

[API and replay guide](backend.md) · [Validation report](wp5-validation.md). The local `make wp5` run passed 124 tests, then verified all 865 payments in step 601 against WP3 and WP4. It produced 10 alerts with explanations and averaged 161.58 payments per second with a p95 request time of 6.89 ms.

## WP6 · Model lifecycle and monitoring

- [x] Set up MLflow with separate metadata storage and credentials.
- [x] Track variables, data versions, parameters, code, artefacts and metrics.
- [x] Register candidates after reproducible training and evaluation.
- [x] Require approval and verify integrity, schema and quality before deployment.
- [x] Exercise rollback to a previous approved version.
- [x] Monitor drift, operational metrics and performance after delayed labels arrive.

[Registry and release guide](lifecycle.md) · [Validation record](wp6-validation.md). The local `make wp6` run passed all 138 tests, registered version 1 in MLflow and linked all 865 stored predictions to the run. The two reports verified that outcomes became available after 24 simulated hours. Approval and deployment were unchanged. GitHub Actions separately tests approval, promotion and rollback in a disposable project.

## WP7 · Investigations

- [x] Connect a React and TypeScript overview and transaction explorer to the API.
- [x] Build a risk-prioritised alert queue and show model contributions and rule evidence.
- [x] Add account history and bounded point-in-time network analysis.
- [x] Visualise related accounts and label limitations of inferred relationships.
- [x] Support case creation, evidence, review outcomes and status history.

[Dashboard and case guide](investigations.md) · [Validation record](wp7-validation.md). The local `make wp7` run passed 160 Python tests and five frontend tests. The replay reused all 865 step-601 predictions and verified 10 alerts. All six [dashboard](http://127.0.0.1:3000) tabs loaded, including the account history and payment network linked from the highest-risk alert. Separate tests exercised alert review, evidence capture, case updates and conflicting edits in a disposable database.

## WP8 · Extensions and final evaluation

- [x] Build a deterministic evidence report for comparison.
- [x] Add optional local AI ranking with restricted evidence retrieval and mandatory human review.
- [x] Evaluate against reviewed cases for factual grounding, completeness, latency and cost.
- [x] Assess the local access and transport boundaries and test backup and restoration of both databases.
- [x] Document measured system benchmarks and research findings with limitations.
- [x] Record a demonstration and prepare verified portfolio and CV entries.

[Case reports](reports.md) · [Final evaluation](wp8-validation.md) · [Architecture and recovery](architecture.md) · [Video and portfolio](portfolio.md)

The local `make wp8-agent` run passed 183 Python tests and six frontend tests. Both report methods retained 37 of 37 expected findings across four reviewed scenarios. The local ranker matched 9 of 12 review priorities and the deterministic method matched 7. Two separate database restores passed, including one with case history. The optional AWS deployment was excluded. Keep this research system on localhost.
