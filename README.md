# Financial Fraud Intelligence Platform

FFIP studies how a fraud alert becomes an investigation. It loads **6.36 million synthetic PaySim payments** into PostgreSQL, trains models on earlier simulation hours and replays later payments through FastAPI. Analysts can trace a score to its model, rules and account history, compare two cited reports, and record a review decision.

[Watch the 65-second demo](docs/demo/ffip-investigation.mp4) · [Architecture](docs/architecture.md) · [Final evaluation](docs/wp8-validation.md) · [Model card](docs/model-card.md) · [Progress](docs/roadmap.md)

[![Local dashboard showing 865 PaySim predictions and ten open alerts](docs/demo/overview.png)](docs/demo/ffip-investigation.mp4)

## Run the final project

Use Docker Desktop with Compose v2, Make and Python 3.10+ for the host scripts. Full training also needs [uv](#working-with-uv) and the [PaySim inputs](#import-paysim). From the project root, choose the command for your setup.

| Starting point | Command |
| --- | --- |
| No data or trained model | `make evaluate` runs the four frozen reporting examples. `make start` checks the database and application using fixtures. |
| Fresh checkout with PaySim | Run `make wp2`, `make wp3`, `make wp4` and `make wp6` in order. Then use one of the WP8 commands below. |
| Existing WP6 or WP7 setup | `make wp8` runs the local checks, replay and deterministic evaluation and serves the dashboard. |
| Include local AI ranking | `make wp8-agent` adds a verified 1.12 GB Qwen model and compares both methods. No API key is needed. |
| Test recovery | `make check-backup` checks an isolated PostgreSQL restore. [Scope and prerequisites](docs/architecture.md#backup-and-recovery) |
| Stop local services | `make down` retains the data and model files. |

Open the [alert queue](http://127.0.0.1:3000/#/alerts), select an alert and create or open an investigation. Choose **Deterministic report**, then **Local AI ranking** if enabled. Expand a finding to check its evidence or download the report as JSON. Only a separate reviewer action records an outcome. See the [report guide](docs/reports.md) and [example report](docs/demo/report.png).

**Local research only.** The application uses synthetic data, plain loopback HTTP and self-reported reviewer names. Keep it off public networks. The [design document](docs/architecture.md) explains database permissions, the optional model’s isolation and the limits of local recovery.

## Measured results

| Workload | Local observation |
| --- | --- |
| [Full import](docs/wp2-validation.md) | 6,362,620 accepted payments, 9,073,900 accounts and zero rejected rows. |
| [SQL plans](docs/wp3-validation.md) | A selective account lookup fell from 222.42 to 0.073 ms median after indexing. A full grouping remained faster in DuckDB. |
| [First-time scoring](docs/benchmarks/wp5-compose.json) | 865 new predictions, 161.58 payments/s, 6.89 ms p95 end to end and 0.172 ms p95 for model inference. |
| [Reviewed investigation examples](docs/wp8-validation.md) | Both drafts retained all 37 reference findings. Fixed ranking matched 7 of 12 reviewer priorities and local AI matched 9. Only four invented cases were reviewed. |
| [Ten replay alerts](docs/benchmarks/wp8-http.json) | Same 92 findings across both methods. First comparison medians were 17 ms per deterministic draft and 870 ms with AI. |
| [Verification](docs/benchmarks/wp8-system.json) | 183 Python tests, 81.55% Python application statement coverage, six frontend tests and two successful restore drills. |

The [database relationships](docs/database.md#relationships), [SQL examples](sql/analytics), [experiment and limitations](docs/wp4-validation.md) and [portfolio notes](docs/portfolio.md) explain the decisions behind the figures.

## Investigate alerts

After [WP6](#track-and-monitor-a-model), run the following command from the project root with Docker Desktop running.

```sh
make wp7
```

Open the [analyst dashboard](http://127.0.0.1:3000). The React and TypeScript dashboard connects to FastAPI through a local Nginx proxy. Search scored payments, open the highest-risk alerts, inspect TreeSHAP contributions and rule evidence, and explore earlier payments between accounts. Create cases from alerts and record evidence, reviewer findings and outcomes. The [walkthrough](docs/investigations.md) explains the graph bounds and time cutoffs.

The command checks the stack and replays step 601 using existing predictions where possible. It preserves reviews, cases and model approvals. Use `make dashboard` to start from stored results without replay. The project uses synthetic data and self-reported reviewer names. Keep it local.

## Track and monitor a model

With Docker Desktop running and the WP2–WP4 inputs already on disk, run the following from the project root.

```sh
make wp6
```

This runs the WP5 checks and replay, starts [local MLflow](http://127.0.0.1:5001), revalidates the pinned candidate and records its data, code, parameters, evaluation and model files. It checks that all 865 step-601 predictions link to the experiment. The first monitoring report withholds outcomes. The second advances the simulated clock by 24 hours. Both reports are under `artifacts/wp6/monitoring/`.

Registration leaves approval and deployment history unchanged. See the [WP6 validation record](docs/wp6-validation.md) and follow the [release guide](docs/lifecycle.md) to review a candidate, promote it, roll back or train a new one. [Current policy](http://127.0.0.1:8000/api/v1/models/current) shows the active version, experiment and deployment mode. The WP5 demonstration remains available until the first approved deployment.

## Score and replay payments

With the full PaySim database, WP3 snapshot and WP4 model in place, run the following from the project root with Docker Desktop running.

```sh
make wp5
```

On a new installation, follow the [import instructions](#import-paysim) and run `make wp2`, `make wp3` and `make wp4` first. The default pinned research model is `wp4-911786e1f4bda9dd`. The [API guide](docs/backend.md) explains how to select a different local run.

The command runs the Compose checks, starts the API, replays the **865 held-out payments in step 601** and checks their stored features, calibrated probabilities, scores and alert decisions against WP3 and WP4. The [local Compose run](docs/wp5-validation.md) passed 124 tests and verified all 865 predictions, including 10 alerts with explanations. The replay averaged 161.58 payments per second with a p95 request time of 6.89 ms.

Open the [interactive API docs](http://127.0.0.1:8000/docs), [alert queue](http://127.0.0.1:8000/api/v1/alerts) or [metrics](http://127.0.0.1:8000/api/v1/metrics). The service binds to localhost and has no authentication. Use synthetic data only.

| Command | Purpose |
| --- | --- |
| `make api` | Migrate, prepare the pinned model and start the API without replaying payments. |
| `make replay REPLAY_ARGS="--start-step 602 --end-step 608 --transactions-per-second 25"` | Replay a new window. Stop with Ctrl-C and repeat the command to resume. |
| `make check-replay` | Recheck the stored step-601 results from `make wp5`. |
| `make down` | Stop the services and retain the database and checkpoints. |

## Train and evaluate the fraud model

If you already have the full WP3 snapshot and the original CSV, run `make wp4`. On a fresh setup, follow the import instructions below and run `make wp2`, then `make wp3` first. The native ML libraries need OpenMP on macOS. Install it with `brew install libomp` if needed.

| Command | What it does |
| --- | --- |
| `make wp4-profile` | Verify the source and snapshot, then inspect the [hourly profile and splits](notebooks/wp4-eda.ipynb). |
| `make wp4` | Run local quality checks and tests, compare the candidates, calibrate the winner, choose a threshold and evaluate the holdout. |
| `make train` | Repeat the offline experiment without the preliminary code checks. |

Each successful run writes a separate folder under `artifacts/wp4/` with the saved estimator, policy, predictions, TreeSHAP explanations, metrics and model card. Training needs no running database. The [training guide](docs/machine-learning.md) also covers the isolated Compose job.

The selected LightGBM model identified **1,598 of 1,600** positive labels with **zero false alerts** in 103,573 held-out PaySim payments. The simulator makes opening balances especially informative. Removing balance features reduced unweighted LightGBM's selection average precision from 0.993 to 0.314. Calibration also worsened the held-out Brier score. These [measured results](docs/wp4-validation.md) apply only to synthetic data.

## Working with uv

[uv](https://docs.astral.sh/uv/guides/projects/) manages Python versions, project dependencies and virtual environments. On a Mac, Terminal is the app you open, zsh or Bash is the shell that interprets your commands, and `uv` is a program you run in that shell.

For example, `uv run --locked --no-editable python -m fraud_platform.ingestion inspect --limit 10000` selects the project environment and runs the same validation code used by the importer. You can use it without activating a virtual environment or starting PostgreSQL.

Install uv once if needed with `brew install uv` on macOS. From the project directory, try these commands.

```sh
uv --version
uv python install 3.12
uv sync --locked --no-editable
uv run --no-sync python --version
uv tree --locked
uv run --no-sync pytest -m "not integration"
```

| File or option | How FFIP uses it |
| --- | --- |
| `.python-version` | Selects Python 3.12 for this directory. |
| `pyproject.toml` | Declares the package, dependency ranges, development tools and quality checks. |
| `uv.lock` | Records resolved versions and package hashes. Commit it alongside dependency changes. |
| `.venv/` | Holds the local Python environment. Git ignores it. |
| `--locked` | Fails if project metadata would require a lockfile update. |
| `--no-editable` | Installs a built wheel, matching the Docker worker. |
| `--no-sync` | Uses the prepared environment. Run `make check` after changes to rebuild and test. |

To add a dependency deliberately, use `uv add package-name` or `uv add --dev tool-name`. Review the changes to both project files and rerun the checks. Docker uses the same lockfile.

## Import PaySim

Put the unmodified `PS_20174392719_1491204439457_log.csv` from [PaySim](https://www.kaggle.com/datasets/ealaxi/paysim1) in `data/raw/`. With uv installed and Docker Desktop running, run the following command from the project root. Allow space for the database, indexes, write-ahead log and temporary files.

```sh
make wp2
```

The workflow validates the full CSV, verifies the project, imports the first simulation hour twice, then loads the remaining rows and checks the database against the [reference totals](docs/wp2-validation.md). The repeated hour should insert **zero** new transactions. If you have a ZIP, run `make download INPUT="$HOME/Downloads/paysim1.zip"` first.

| Command | What you can check |
| --- | --- |
| `make download` | Prepare the original CSV and save its SHA-256 manifest. |
| `make inspect` | Validate the full CSV without a database and print a JSON quality report. |
| `make ingest-sample` | Import all 2,708 payments from the first simulation hour. |
| `make ingest` | Load the complete release and verify the expected totals before commit. |
| `make report` | Compare staging, transaction and label counts and inspect rejections. |
| `make check-data` | Fail if the full database disagrees with the source profile. |

The full Docker Compose run loaded **6,362,620 transactions** and **9,073,900 accounts** with **zero rejected rows**. The [validation record](docs/wp2-validation.md) includes the CSV checksum, fraud and simulator flag counts, storage and timings. Run `make wp2` to populate your persistent Docker database.

## Analyse the imported payments

After `make wp2` has populated the Docker volume, run `make wp3`. It checks the installation and full database, runs the reports, exports and independently checks the features, then compares PostgreSQL and DuckDB on the same payments. Keep the original CSV in place. Allow several GiB for intermediate data, sorting and index construction.

| Command | Output |
| --- | --- |
| `make analytics` | Counts, fraud rates by type and time, account activity and a bounded historical network |
| `make features` | A versioned `features.parquet` and `manifest.json` under `data/processed/` |
| `make check-features` | An independent comparison with the complete CSV using DuckDB on the host |
| `make benchmark` | Query timings, execution plans and index sizes under `artifacts/wp3/` |

The [feature guide](docs/analytics.md) explains the 30 inputs, two alignment columns and time cutoffs. The [validation record](docs/wp3-validation.md) covers the local Compose run, the independent checks and the benchmark limitations. Results on synthetic data cannot predict production fraud detection performance.

## Start without downloading PaySim

Use a terminal in this directory with Git, Make, Python 3.10+ for the credential helper, and Docker Desktop running with Compose v2. The containers run Python 3.12. The first build needs internet access for images and packages. Apple Silicon runs the native ARM64 images.

```sh
make start
```

This initialises a local Git repository on `main` if needed. It generates five local passwords once, builds the Python images, waits for PostgreSQL to accept the project login, applies Alembic migrations and runs the example and test suite. It leaves PostgreSQL running. It does not create a remote, commit or publish anything.

A successful run shows `0007_reports (head)`, the following result and a passing test suite with no skipped integration tests.

```text
Loaded 5 temporary rows. Before step 3: 2 transactions, 52.50 units.
Committed successfully. The temporary table has been dropped.
```

The total is `12.50 + 40.00`. The two step-3 payments and one step-4 payment are excluded. Try changing the cutoff in the [SQL exercise](docs/infrastructure.md#try-the-time-cutoff) to see why this matters.

| Command | Purpose |
| --- | --- |
| `make check` | Run Ruff, strict mypy and unit tests locally with uv and Python 3.12. No database required. |
| `make plan` | Render the migration SQL locally with uv, without connecting to a database. |
| `make verify` | Repeat the full Compose build, migration, demo and checks. |
| `make sql` | Open a PostgreSQL prompt as `ffip_owner`. Use `\dn` to list schemas and `\q` to quit. |
| `make logs` | Show recent database logs. |
| `make down` | Stop the containers. Retain the named PostgreSQL volume. |

If Docker is unavailable, start with `make check` and `make plan`. The [infrastructure guide](docs/infrastructure.md) covers the individual steps and troubleshooting.

## What runs

```mermaid
flowchart TD
    Start["make start"] --> Build["Build worker and checks images"]
    Start --> DB["PostgreSQL 17"]
    DB --> Volume[("pgdata volume")]
    Build --> Migrate["Alembic upgrade"]
    DB -->|Login succeeds| Migrate
    Migrate --> Demo["Python COPY example"]
    Demo --> Tests["Quality and integration checks"]
    Tests --> Temp["Disposable PostgreSQL test service"]
    CSV["Read-only PaySim CSV"] --> Ingest["Ingestion job"]
    Ingest -->|Validated batches| DB
    DB -->|Completed-hour history| Features["SQL features"]
    Features --> Export["DuckDB Parquet export"]
    CSV --> Check["Independent history checks"]
    Export --> Check
    Check --> Train["Chronological training and selection"]
    Train --> Calibrate["Calibrate probabilities"]
    Calibrate --> Freeze["Choose and freeze threshold"]
    Freeze --> Test["Held-out evaluation and TreeSHAP"]
    Demo -->|Temporary rows| DB
    Freeze -->|WP5 demo| API["FastAPI scoring"]
    Test --> Registry["MLflow tracking and registry"]
    Registry --> Approval["Review and approve a version"]
    Approval -->|Verified deployment| API
    DB -->|Predictions and delayed outcomes| Monitoring["Drift and performance reports"]
    Export -->|Step and source row only| Replay["Replay worker"]
    Replay -->|HTTP| API
    DB -->|Completed hours| API
    API -->|Prediction, evidence and alert| DB
    UI["React investigations dashboard"] -->|Nginx| API
    API -->|Historical network and case records| DB
    DB -->|Restricted report function| Reports["Cited investigation report"]
    Reports -->|Eligible findings| Rank["Optional local Qwen"]
    Rank -->|Three validated keys| Reports
    Reports --> API
```

The main PostgreSQL service uses a persistent volume. Checks run on a separate temporary PostgreSQL service. The worker and importer use `postgres:5432` while the tests use `testdb:5432` on the same internal network. It publishes no host port. The [database bootstrap](docker/bootstrap.sql) sets up the migration login on a fresh volume. The [first migration](migrations/versions/0001_namespaces.py) creates six schemas. The [second migration](migrations/versions/0002_paysim.py) creates the tables and indexes. The [third migration](migrations/versions/0003_analytics.py) defines the analytics views and bounded network search. The [fourth migration](migrations/versions/0004_scoring.py) adds scoring, review history and restricted access to completed-hour features. The [Python example](src/fraud_platform/demo.py) uses psycopg 3 for bulk input and exact decimal amounts. Alembic uses SQLAlchemy 2 to manage the migration connection.

| Schema | Purpose |
| --- | --- |
| `staging` | Raw input, rejected records and post-transaction fields |
| `core` | Accounts and facts available before a transaction completes |
| `analytics` | Historical activity and point-in-time features |
| `ml` | Isolated labels, model metadata, experiment links and predictions |
| `fraud` | Rule evidence, alerts and investigations |
| `audit` | Pipeline runs, alert reviews and model release history |

The [fifth migration](migrations/versions/0005_lifecycle.py) adds the registry links and release history. MLflow stores its own metadata in the separate `ffip_mlflow` database and its files in the `mlartifacts` volume. The [sixth migration](migrations/versions/0006_investigations.py) adds bounded account queries, case links, evidence snapshots and a revision history. The [seventh migration](migrations/versions/0007_reports.py) grants the read-only reporting login access to one case-scoped query.

## Data and scope

The five-row startup example uses invented amounts in simulated units. The separate PaySim importer processes the original file in source order. A row number identifies a record in that file. It does not establish which payments were observable within an hour. At step 3, only transactions from steps 1 and 2 count as history.

PaySim is synthetic. Its fraud mechanisms are limited, steps only identify hours and the dataset lacks reliable identity, device, location and IP data. Account connections cannot establish common ownership. Scores on this simulator cannot establish effectiveness on real banking data. This project is for research and demonstration only. Do not use it to block payments or make decisions about people.

## Development

Use `uv sync --locked --no-editable` to install the project as a wheel, matching the worker. Run `make check` after source or SQL changes to refresh it. The [CI workflow](.github/workflows/ci.yml) runs on pushes and pull requests in GitHub. It uses a disposable Compose project to check the build, forward migration, sample, tests, downgrade and re-upgrade. It also replays four generated payments twice, exercises MLflow registration and rollback with two test policies and checks partial label availability. It builds and tests the React dashboard, checks report generation through the proxy, evaluates the deterministic examples and exercises a disposable restore. Hosted checks do not download the optional ranking model. The local `make verify` command never downgrades your database.

Keep `.env`, database dumps, raw and processed datasets, trained models, row-level scores and local notes out of commits. The migration login can change schemas. The scoring service uses the separate restricted login `ffip_api`. Keep this setup local.
