# WP1 · How the first run works

**Goal.** A fresh checkout should reach a tested PostgreSQL database with one command. The acceptance check is `make start` with a new volume, followed by `make verify` with the existing volume. Both runs should reach the same migration revision and the same sample total.

## Follow the first run

1. **Local setup.** `make init` creates a Git repository only if `.git` is absent. `make env` creates `.env` with owner-only permissions. It uses separate random values for the cluster administrator, `ffip_owner`, `ffip_api`, `ffip_report` and `ffip_mlflow`. On an existing installation it appends missing API, reporting and tracking passwords without rotating existing credentials.
2. **Build.** The [Dockerfile](../Dockerfile) describes how to build an image, the filesystem and startup command used by each container. The build stage installs packages from `uv.lock` before copying source files, so changing an application file can reuse the dependency layer. The worker image contains the installed package and migrations. The checks image adds the developer tools and tests. Both run as a non-root user.
3. **Start the database.** `make up` starts only PostgreSQL. On an empty volume, the PostgreSQL image runs [bootstrap.sql](../docker/bootstrap.sql) through `psql`. It creates `ffip_owner` with permission to create schemas and temporary tables in `ffip` and the revision table in `public`. The role cannot create databases or administer other roles. The health check runs `SELECT 1` over TCP as that login. After startup, `make up` runs [api-role.sql](../docker/api-role.sql) inside the database service so existing volumes also have the API and reporting logins for migrations 0004 and 0007. The temporary test service runs that script during initialisation.
4. **Migrate.** Alembic connects through SQLAlchemy using the project login. It records applied revisions in `public.alembic_version`. A second `upgrade head` skips applied revisions. An unexpected existing schema makes the first migration fail so that somebody else's tables cannot be silently adopted. A downgrade uses PostgreSQL's default restrictive drop behaviour. A non-empty schema stops the transaction. The second migration also refuses to drop populated PaySim tables.
5. **Load and query.** The [demo](../src/fraud_platform/demo.py) sends five rows through psycopg's `COPY FROM STDIN` stream. PostgreSQL receives values from the client without needing a path on the database server. The parameterised aggregate counts rows and sums `NUMERIC(20,2)` values using a strict time cutoff. `COALESCE` returns zero for an empty history. The temporary table belongs to this session and disappears on commit.
6. **Test.** `make verify` runs the demo and the checks image. The checks image migrates the separate `testdb` service with temporary storage. Integration tests verify the database role, ownership, time cutoff, ingestion, rollback, constraints, cleanup and repeated loading. A test inserts large payments at the cutoff and in the future. The earlier aggregate must remain unchanged.

## Inspect the running database

Run `make sql` after startup. At the `ffip=>` prompt, try the following commands.

```sql
SELECT current_database(), current_user;
SELECT version_num FROM public.alembic_version;
```

The first statement identifies the active database and role. The second shows the applied revision. Use `\dn` to see which role owns each schema. You should see six project schemas alongside `public`. The demo table has already been dropped.

## Try the time cutoff

Paste this setup into the same `psql` session. This exercise keeps a separate temporary table until you disconnect.

```sql
CREATE TEMP TABLE practice_payments (
    step integer,
    kind text,
    amount numeric(20, 2)
);

INSERT INTO practice_payments VALUES
    (1, 'PAYMENT',   12.50),
    (2, 'TRANSFER',  40.00),
    (3, 'CASH_OUT',  90.00),
    (3, 'PAYMENT',    7.50),
    (4, 'TRANSFER', 100.00);
```

Write each query yourself before checking the result.

1. Find the payment count and total known **before** step 3. Which comparison operator excludes both step-3 rows?
2. Repeat the query for step 4. Explain the change in the total.
3. For the history before step 4, group by `kind` and return each group's count and total. Which kind accounts for the most value?
4. Add a new payment at step 4. Predict which of the previous results should change, then rerun the queries.

<details>
<summary>Expected results and hints</summary>

Use `WHERE` to restrict the input before aggregation. `COUNT(*)` counts rows, `SUM(amount)` adds their values and `GROUP BY kind` gives one result per type.

| Cutoff | Earlier rows | Total |
| --- | ---: | ---: |
| 3 | 2 | 52.50 |
| 4 | 4 | 150.00 |

Before step 4, `CASH_OUT` contributes 90.00 from one row, `TRANSFER` contributes 40.00 from one row and `PAYMENT` contributes 20.00 from two rows. A new step-4 payment cannot change any of these answers. File order cannot tell us which other payments were observable within the same hour.

</details>

Use `\q` to leave. A temporary table belongs to the connection, so the next session starts clean.

## Migration workflow

With a local Python 3.12 environment and uv, `make plan` renders SQL for review without a server or credentials. When the next schema change has been designed, generate a revision on the host so that the file stays in the repository.

```sh
uv run --locked --no-editable alembic revision -m "describe the schema change"
```

Implement both directions, remove unused imports, review the SQL and run `make verify`. Keep applied revisions immutable. The worker is rebuilt from your source before it runs, so a file generated inside a disposable container would be lost.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Docker cannot connect | Start Docker Desktop, wait for its engine, and run `docker info` in your terminal. Use `make check` for the independent Python checks. |
| Missing or empty password | Run `make env` if the file is absent. If you copied `.env.example`, fill in all three values. Compose also reads exported environment variables, which can override the file. |
| Database remains unhealthy | Use `make logs`. Check that the original credentials still match the named volume. The bootstrap script runs only on first initialisation. Changing `.env` alone cannot rotate the administrator or owner password. |
| A host client cannot reach localhost | The Compose database has no published host port. Use `make sql` inside the network. The hostname `postgres` resolves inside Compose. |
| Tests skip the integration suite | The local unit command deliberately excludes it. `make verify` enables `FFIP_INTEGRATION=1` within the checks container. |

`make down` retains the database volume. Removing a volume destroys its contents. A persistent volume helps across restarts but does not provide a backup.
