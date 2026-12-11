# FFIP progress tracker

**Current work package · WP1 infrastructure**  
Last local review · 11 December 2026

Each checkbox represents a deliverable. Acceptance of each work package requires its end-to-end checks. The remaining work is grouped into the 47 tasks proposed in the specification. Optional extensions stay behind the core MVP.

## WP1 · Infrastructure

- [ ] Initialise the local Git repository and review the first commit. Public GitHub publication remains a separate decision.
- [x] Set up Python 3.12, the installable package and a checked `uv.lock`.
- [x] Write the multi-stage Dockerfile for the worker and checks.
- [x] Configure PostgreSQL 17, private networking, local credentials, role setup, a health check and persistent storage.
- [x] Configure Alembic and the reversible six-schema migration.
- [x] Add pytest, Ruff, mypy and a GitHub Actions workflow.

**Acceptance pending.** Run `make start` from the project directory with Docker Desktop running. It should initialise Git, build both images, connect using `ffip_owner`, reach `0001_namespaces` and pass all tests. Repeat `make verify` to exercise the existing volume. The [walkthrough](infrastructure.md) explains each step.

| Check | Evidence so far |
| --- | --- |
| Python environment | The lock check, package build, installed dependency check, Ruff and strict mypy passed on Apple Silicon. |
| Tests | 15 unit tests passed, including an isolated import of the installed wheel. The three live integration tests require Compose. |
| Migration | An embedded PostgreSQL 17.5 instance applied the rendered upgrade, refused a downgrade with a non-empty schema, then completed an empty downgrade and re-upgrade. |
| Example | The embedded engine reproduced the 52.50 cutoff result. Its bulk input used an in-memory file. The psycopg client stream still needs the live run. |
| Containers | Compose configuration passed validation. The local development session could not access Docker's socket. Image builds and container startup are unverified. |
| Version control | The development session could write source files but could not create `.git`. No remote or GitHub Actions run exists for this setup. |

**What this establishes.** The project defines repeatable database setup, schema boundaries, transactional SQL and a testable rule for excluding future information. It provides no evidence yet about full-dataset throughput, detection quality or production readiness.

Suggested first commit after reviewing `git status --short` and confirming that secrets and personal notes are excluded.

```text
chore: bootstrap FFIP with PostgreSQL, Alembic and automated checks
```

## WP2 · Database and ingestion

Start once WP1 passes. Use a chronological development subset before a full import.

- [ ] Record PaySim's source, checksum, data dictionary and validation rules.
- [ ] Design the accounts, transactions, labels, staging and audit tables and their relationships.
- [ ] Add versioned migrations with keys, checks and candidate indexes.
- [ ] Stream validated rows with `COPY` and quarantine invalid records with reasons and run IDs.
- [ ] Reconcile counts, confirm referential integrity and test repeat imports and failure recovery.
- [ ] Load the full validated dataset and report actual counts, rejected rows and resource use.

## WP3 · SQL and analytics

- [ ] Write exploratory queries and document findings about time, type and imbalance.
- [ ] Build account activity summaries and point-in-time rolling windows.
- [ ] Investigate counterparties and bounded historical networks with joins and recursive CTEs.
- [ ] Verify hand-calculated fixtures and test invariance to current and future rows.
- [ ] Produce reproducible feature snapshots and versioned Parquet exports.
- [ ] Compare plans before and after indexing, storage costs and comparable DuckDB workloads.

## WP4 · Machine learning

- [ ] Inspect fraud prevalence by step and freeze chronological split boundaries.
- [ ] Compare majority, rules and logistic regression baselines.
- [ ] Train LightGBM and XGBoost with controlled class-weighting comparisons.
- [ ] Measure the effects of behaviour, network and balance features.
- [ ] Separate probability calibration from threshold optimisation using validation periods.
- [ ] Evaluate a held-out period, report uncertainty and costs, explain predictions and write a model card.

## WP5 · Backend and replay

- [ ] Build FastAPI validation, readiness, error responses and pooled database access.
- [ ] Restrict online history to completed steps and exclude outcomes and labels from inputs.
- [ ] Store calibrated probabilities, risk scores, model versions and feature snapshots.
- [ ] Store rule evidence separately and create reviewable alerts atomically.
- [ ] Replay transactions with rate controls, checkpoints and idempotent retries.
- [ ] Run the end-to-end MVP in Compose and measure throughput and latency.

## WP6 · Model lifecycle and monitoring

- [ ] Set up MLflow with separate metadata storage and credentials.
- [ ] Track variables, data versions, parameters, code, artefacts and metrics.
- [ ] Register candidates after reproducible training and evaluation.
- [ ] Require approval and verify integrity, schema and quality before deployment.
- [ ] Exercise rollback to a previous approved version.
- [ ] Monitor drift, operational metrics and performance after delayed labels arrive.

## WP7 · Investigations

- [ ] Connect a React and TypeScript overview and transaction explorer to the API.
- [ ] Build a risk-prioritised alert queue and show model contributions and rule evidence.
- [ ] Add account history and bounded point-in-time network analysis.
- [ ] Visualise related accounts and label limitations of inferred relationships.
- [ ] Support case creation, evidence, review outcomes and status history.

## WP8 · Extensions and final evaluation

- [ ] Build a deterministic evidence report for comparison.
- [ ] If justified, add an agent with approved read-only tools and mandatory human review.
- [ ] Evaluate against reviewed cases for factual grounding, completeness, latency and cost.
- [ ] Assess optional deployment with access controls, transport security and tested backups.
- [ ] Publish measured benchmark and research findings with limitations.
- [ ] Prepare a demonstration and update portfolio claims using verified results only.
