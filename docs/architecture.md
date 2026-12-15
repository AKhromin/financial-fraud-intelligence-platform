# FFIP · Technical design

FFIP follows a synthetic payment from a source file to an analyst’s decision. The central design constraint is time. A replayed payment can use its opening facts and history from earlier hours. The simulator’s outcome is available to evaluation jobs separately. An analyst can later inspect the original decision even if the model or the account history changes.

[Setup](../README.md) · [Database design](database.md) · [Analytical SQL](analytics.md) · [Research results](wp8-validation.md) · [Walkthrough](demo/ffip-investigation.mp4)

## Components and trust boundaries

| Component | Responsibility and interface |
| --- | --- |
| Python 3.12, psycopg, PostgreSQL 17 | Validate source rows, load batches with COPY, reconcile results, enforce constraints and compute historical activity. |
| Alembic, SQLAlchemy | Apply [versioned migrations](../migrations/versions) and manage the API’s separate connection pools. |
| DuckDB, Parquet | Verify the feature snapshot independently of the live SQL queries and prepare the chronological training matrices. |
| scikit-learn, LightGBM, XGBoost | Compare baselines and trees, calibrate, freeze a threshold and evaluate held-out predictions. |
| MLflow | Record experiments and model versions in separate metadata and artefact storage. Release decisions live in FFIP. |
| FastAPI, Uvicorn, replay worker | Score inputs, resolve replay keys, persist predictions atomically and resume from checkpoints. |
| React, TypeScript, Nginx, NetworkX | Serve the analyst interface, proxy same-origin API requests, inspect bounded graphs and record case revisions. |
| Optional llama.cpp and Qwen | Rank existing evidence for human review. Only the API and offline benchmark share the internal inference network with this service. |

```mermaid
flowchart LR
    CSV[PaySim CSV] --> Import[Validation and COPY]
    Import --> DB[(FFIP PostgreSQL)]
    DB --> SQL[Completed-hour SQL]
    SQL --> Snapshot[Versioned Parquet]
    CSV --> Check[DuckDB checks]
    Snapshot --> Check
    Check --> Training[Training and validation]
    Training --> Registry[MLflow]
    Registry --> Review[Human approval and integrity checks]
    Review --> Release[Local policy files]
    Snapshot --> Keys[Replay keys]
    Keys --> API[FastAPI]
    Release --> API
    Training -->|Pinned research mode| API
    DB -->|Earlier facts| API
    API -->|Scores, evidence, reviews| DB
    DB --> Monitor[Delayed-label monitoring]
    Monitor --> API
    UI[Browser and Nginx] <--> API
    DB -->|Read-only function| Report[Cited findings]
    Report -->|Eligible keys and statements| Rank[Optional local Qwen]
    Rank -->|Three validated keys| Report
    Report --> API
```

## Stored relationships

The [import diagram](database.md#relationships) covers file identity, account keys and isolated labels. Online scoring keeps its own copy of the presented facts. A replay maps to a specific imported row. A manual submission has no imported source key. This separation prevents replay from double counting the source history.

```mermaid
erDiagram
    TRANSACTIONS |o--o| SCORING_TRANSACTIONS : "optional source_row_id"
    SCORING_TRANSACTIONS ||--o{ PREDICTIONS : receives
    MODEL_VERSIONS ||--o{ PREDICTIONS : produces
    MODEL_VERSIONS ||--o| CANDIDATES : registers
    CANDIDATES ||--o{ MODEL_ACTIONS : records
    PREDICTIONS ||--o{ RULE_HITS : explains
    RULES ||--o{ RULE_HITS : matches
    PREDICTIONS ||--o| ALERTS : triggers
    ALERTS ||--o{ ALERT_REVIEWS : reviewed
    ALERTS ||--o{ CASE_ALERTS : linked
    INVESTIGATION_CASES ||--|{ CASE_ALERTS : includes
    INVESTIGATION_CASES ||--|{ CASE_STATUS_HISTORY : revised
    CASE_STATUS_HISTORY ||--o{ CASE_EVIDENCE : captures
    CASE_ALERTS ||--|{ CASE_EVIDENCE : preserves
```

1. **Import.** A full-file hash and physical row number identify the accepted release and its rows. A failed data transaction rolls back. The audit record explains the attempt. [Import and reconciliation](database.md)
2. **Features.** Offline windows end at the previous complete hour. The online query probes the same historical boundaries using the focal payment. Replay uses imported history. Manual API scoring adds earlier manual submissions. [SQL and plans](wp3-validation.md) · [Online function](../migrations/sql/0004/online_features.sql)
3. **Selection and serving.** Calibration, threshold tuning and holdout use disjoint periods. The service verifies the pinned artefact and rechecks deployment state. An approved deployment takes precedence over explicit research mode. [Experiment](machine-learning.md) · [Release and rollback](lifecycle.md)
4. **Scoring.** A transaction-scoped lock serialises concurrent submissions with the same key. A matching retry reuses the prediction for that policy. Changed facts conflict. The prediction, rule hits and any alert commit together. [API contract](backend.md)
5. **Investigations.** A new link captures an immutable alert snapshot. The analyst can attach a point-in-time account snapshot. A stale case revision fails before the update commits. [Case workflow](investigations.md)
6. **Reports.** The reporting connection executes one parameterised query for a case and linked alert. It releases the read-only transaction before inference. Python checks the party IDs, time cutoffs and response schema. The optional model can choose which three statements lead. A separate reviewer action determines the outcome. [Reporting contract](reports.md)

## Local access and deployment assessment

This is a single-workstation demonstration using synthetic inputs. PostgreSQL has no published port. The browser, API and optional tracking service bind to loopback. The UI uses plain HTTP and self-reported reviewer names. The local network boundary is essential. No external service or cloud infrastructure was deployed.

| Principal | Access |
| --- | --- |
| Cluster administrator | Database and role bootstrap, backup and recovery. Its credential stays in the PostgreSQL service. |
| `ffip_owner` | Migrations and maintenance jobs, source ingestion, evaluation and model lifecycle operations. |
| `ffip_api` | Scoring and review operations with restricted historical functions. Cannot read raw labels or change saved evidence. |
| `ffip_report` | Connects with read-only transactions and can execute [one case function](../migrations/sql/0007/reports.sql). No direct case, source, label or review-table access. Even overriding the transaction default gives no table write grants. |
| `ffip_mlflow` | Separate tracking database. No access to the FFIP application database. |
| Local ranker | Read-only model file. No database account, host listener, case mutation interface or external API key. |

The API process holds both application and report credentials. The reporting role limits the report query path. The model runs in a separate container. The platform has no user-level authorisation or tenant isolation. A local caller with access to the API can submit reviews. Keep the ports private and use synthetic records only.

**External exposure is out of scope.** A separate deployment would require authenticated identities with analyst and administrator permissions, authorisation on each case and model action, HTTPS and protected service connections, credential rotation, request limits, reviewed dependency and image scans, and monitored recovery exercises. The current local backup is unencrypted. A remote installation would also need encrypted, access-controlled copies and an agreed retention schedule.

## Backup and recovery

Pause ingestion, replay, case edits and tracking writes. From the project root run `make check-backup`. The [drill](../scripts/recovery.py) migrates through the Make target, captures PostgreSQL custom-format dumps for `ffip` and any `ffip_mlflow` database, and writes an owner-only directory under `artifacts/wp8/backups/<UTC timestamp>/`. The manifest contains the SHA-256 digest, bytes, row counts and timings. Do not publish dumps or credentials.

Each drill uses a fresh, randomly named Compose project with its own database volume. It recreates roles from the local environment and restores with `pg_restore --exit-on-error`. It compares table and materialised-view counts, the application migration head, transaction sum, report permission and fingerprints of case evidence and history. It writes `verified.json` only on success. The normal drill removes only the throwaway project. Inspect the failure and rerun with writes paused if the signatures differ. A manifest by itself does not establish recovery.

For a rehearsal that needs a live copy, use `python3 scripts/recovery.py --keep` on a migrated stack. The command prints the clone name and its exact cleanup command. Use the printed name in place of `CLONE`, with unused loopback ports.

```sh
COMPOSE_PROJECT_NAME=CLONE FFIP_API_PORT=8808 FFIP_DASHBOARD_PORT=3308 make wp8-agent
```

The clone isolates PostgreSQL data. The Compose definition still uses the checkout’s bind mounts for models, replay checkpoints and evaluation files. Use a separate checkout if those must also be isolated. Never point a restore at the populated source database.

**Recovery boundary.** This validates a logical database restore. The original PaySim release, Parquet snapshot, trained files, release directories, MLflow artefact volume, local passwords and replay checkpoints have separate lifecycles. Retain those inputs and verify model hashes before attempting service recovery. The database dumps alone cannot restore the entire workstation. No recovery-time or data-loss guarantee follows from a local rehearsal.
