# Financial Fraud Intelligence Platform

FFIP is a research project for studying fraud detection on synthetic mobile-money transactions. The first milestone sets up PostgreSQL and demonstrates a rule that will matter throughout the project. At simulation step 3, a prediction may use steps 1 and 2. It must exclude **every** payment in step 3, even if an earlier row in the file has the same step.

**Current stage · WP1 infrastructure.** The project includes a database setup, a versioned migration, a temporary payment example and automated checks. Persistent financial tables, PaySim ingestion, model training, scoring and a dashboard are future milestones. See the [progress tracker](docs/roadmap.md).

## Start locally

Use a terminal in this directory with Git, Make, Python 3.10+ for the credential helper, and Docker Desktop running with Compose v2. The containers run Python 3.12. The first build needs internet access for images and packages. Apple Silicon runs the native ARM64 images.

```sh
make start
```

This initialises a local Git repository on `main` if needed. It generates two local passwords once, builds the Python images, waits for PostgreSQL to accept the project login, applies Alembic migrations and runs the example and test suite. It leaves PostgreSQL running. It does not create a remote, commit or publish anything.

A successful run shows `0001_namespaces (head)`, the following result and a passing test suite with no skipped integration tests.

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
    Demo -->|Temporary rows| DB
    Tests -->|Check role and schemas| DB
```

Only PostgreSQL stays up. Compose connects the short-lived Python jobs to `postgres:5432` on an internal network. It publishes no host port. The [database bootstrap](docker/bootstrap.sql) sets up the migration login on a fresh volume. The [first migration](migrations/versions/0001_namespaces.py) creates six schemas. The [Python example](src/fraud_platform/demo.py) uses psycopg 3 for bulk input and exact decimal amounts. Alembic uses SQLAlchemy 2 to manage the migration connection.

| Schema | Intended contents |
| --- | --- |
| `staging` | Raw input, rejected records and post-transaction fields |
| `core` | Accounts and facts available before a transaction completes |
| `analytics` | Historical activity and point-in-time features |
| `ml` | Isolated labels, model metadata and predictions |
| `fraud` | Rule evidence, alerts and investigations |
| `audit` | Pipeline runs and recorded changes |

## Data and scope

The demonstration uses five invented payments in simulated units. No dataset download is required. WP2 will start with a chronological subset of PaySim and record the source and checksum before scaling up. Full-dataset throughput remains unmeasured.

PaySim is synthetic. Its fraud mechanisms are limited, steps only identify hours and the dataset lacks reliable identity, device, location and IP data. Account connections cannot establish common ownership. Scores on this simulator cannot establish effectiveness on real banking data. This project is for research and demonstration only. Do not use it to block payments or make decisions about people.

## Development

Use `uv sync --locked --no-editable` to install the project as a wheel, matching the worker. Run `make check` after source changes to refresh it. The [CI workflow](.github/workflows/ci.yml) runs on pushes and pull requests in GitHub. It uses a disposable Compose project to check the build, forward migration, sample, tests, downgrade and re-upgrade. The local `make verify` command never downgrades your database.

Keep `.env`, database dumps, raw and processed datasets, and local notes out of commits. The migration login can change schemas. A future scoring service will require a separate login with restricted access. Keep this setup local.
