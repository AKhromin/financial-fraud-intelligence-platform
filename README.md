# Financial Fraud Intelligence Platform

FFIP is a research project for studying fraud on synthetic mobile-money transactions. It loads PaySim into PostgreSQL and keeps the evidence available before a payment separate from the outcomes recorded afterwards. PostgreSQL now computes historical activity using only completed hours. DuckDB writes and checks the resulting Parquet snapshot.

**WP3 · SQL and analytics** — [Feature guide](docs/analytics.md) · [Measured results](docs/wp3-validation.md) · [Database](docs/database.md) · [Infrastructure](docs/infrastructure.md) · [Progress](docs/roadmap.md)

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

This initialises a local Git repository on `main` if needed. It generates two local passwords once, builds the Python images, waits for PostgreSQL to accept the project login, applies Alembic migrations and runs the example and test suite. It leaves PostgreSQL running. It does not create a remote, commit or publish anything.

A successful run shows `0003_analytics (head)`, the following result and a passing test suite with no skipped integration tests.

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
    Demo -->|Temporary rows| DB
```

The main PostgreSQL service uses a persistent volume. Checks run on a separate temporary PostgreSQL service. The worker and importer use `postgres:5432` while the tests use `testdb:5432` on the same internal network. It publishes no host port. The [database bootstrap](docker/bootstrap.sql) sets up the migration login on a fresh volume. The [first migration](migrations/versions/0001_namespaces.py) creates six schemas. The [second migration](migrations/versions/0002_paysim.py) creates the tables and indexes. The [third migration](migrations/versions/0003_analytics.py) defines the analytics views and bounded network search. The [Python example](src/fraud_platform/demo.py) uses psycopg 3 for bulk input and exact decimal amounts. Alembic uses SQLAlchemy 2 to manage the migration connection.

| Schema | Purpose |
| --- | --- |
| `staging` | Raw input, rejected records and post-transaction fields |
| `core` | Accounts and facts available before a transaction completes |
| `analytics` | Historical activity and point-in-time features |
| `ml` | Isolated labels, model metadata and predictions |
| `fraud` | Rule evidence, alerts and investigations |
| `audit` | Pipeline runs and recorded changes |

## Data and scope

The five-row startup example uses invented amounts in simulated units. The separate PaySim importer processes the original file in source order. A row number identifies a record in that file. It does not establish which payments were observable within an hour. At step 3, only transactions from steps 1 and 2 count as history.

PaySim is synthetic. Its fraud mechanisms are limited, steps only identify hours and the dataset lacks reliable identity, device, location and IP data. Account connections cannot establish common ownership. Scores on this simulator cannot establish effectiveness on real banking data. This project is for research and demonstration only. Do not use it to block payments or make decisions about people.

## Development

Use `uv sync --locked --no-editable` to install the project as a wheel, matching the worker. Run `make check` after source or SQL changes to refresh it. The [CI workflow](.github/workflows/ci.yml) runs on pushes and pull requests in GitHub. It uses a disposable Compose project to check the build, forward migration, sample, tests, downgrade and re-upgrade. The local `make verify` command never downgrades your database.

Keep `.env`, database dumps, raw and processed datasets, and local notes out of commits. The migration login can change schemas. A future scoring service will require a separate login with restricted access. Keep this setup local.
