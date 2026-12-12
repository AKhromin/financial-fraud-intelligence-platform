# WP2 · PaySim import and database design

The goal is to turn each valid record into one transaction with two valid account references and one label. A repeat import must add zero duplicate transactions. A failed batch must leave earlier successful runs intact.

## Run the importer

Use Python 3.12 through uv, Make, Docker Desktop with Compose v2, and the [WP1 setup](infrastructure.md). Leave space for indexes, temporary files and PostgreSQL's write-ahead log in addition to the final database.

1. Put the unmodified `PS_20174392719_1491204439457_log.csv` in `data/raw/`. For a local ZIP, run `make download INPUT="$HOME/Downloads/paysim1.zip"` instead. The optional `make download` can fetch the public archive when the CSV is absent. It reuses an existing file and writes a local checksum manifest.
2. Run `make wp2`. This validates the full file before any import, verifies the containers and migrations, imports all 2,708 rows in step 1, repeats the sample, loads the complete file and runs the reports. The CSV is mounted read-only in the ingestion container. The server receives validated values via the PostgreSQL client connection.
3. Compare the output with the [reference totals](wp2-validation.md). Use `make report` on any prefix. Use `make check-data` for an independent full-release check that exits with an error on mismatch. Keep the same database volume for retries.

To explore the individual stages, use `make inspect`, `make ingest-sample` and `make ingest`. The CLI accepts a path, an optional positive `--limit` for a prefix, or `--expect-full` for the documented release. A limit counts physical data lines, including any rejected records. The checksum always covers the **entire file**.

## Relationships

The [Alembic migration](../migrations/versions/0002_paysim.py) creates these tables in the WP1 schemas. The diagram shows the required relationships after a successful import. The loader verifies the one-to-one counts before commit.

```mermaid
erDiagram
    PIPELINE_RUNS ||--o{ PAYSIM_TRANSACTIONS : "first accepted"
    PIPELINE_RUNS ||--o{ REJECTED_ROWS : quarantined
    PAYSIM_TRANSACTIONS ||--|| TRANSACTIONS : "source_row_id"
    ACCOUNTS ||--o{ TRANSACTIONS : origin
    ACCOUNTS ||--o{ TRANSACTIONS : destination
    TRANSACTIONS ||--|| TRANSACTION_LABELS : "transaction_id"
```

| Table | Key and responsibility |
| --- | --- |
| `audit.pipeline_runs` | UUID per attempt, full-file SHA-256, row limit, counts, times, status and error |
| `staging.paysim_transactions` | Original one-based data row number, first importing run and all validated fields |
| `staging.rejected_rows` | Composite key of run and source row, original bytes and rejection reason |
| `core.accounts` | Generated ID, unique external identifier, inferred type and earliest appearance on either side |
| `core.transactions` | Generated ID, unique staged row, two account foreign keys and pre-payment facts |
| `ml.transaction_labels` | Transaction ID as both primary and foreign key, with a single ground-truth boolean |

### Source dictionary

| PaySim field | Validation and destination |
| --- | --- |
| `step` | Non-negative 32-bit integer. Accepted rows must be in non-decreasing order. Stored directly as the simulation hour. |
| `type` | Trim, uppercase and replace hyphens with underscores. Accept CASH_IN, CASH_OUT, DEBIT, PAYMENT or TRANSFER. |
| `amount` | Non-negative exact amount in simulated units. Store as NUMERIC(20,2). |
| `nameOrig` | Origin account. Map the external identifier to an internal account ID. |
| `oldbalanceOrg` | Origin balance before payment. Preserve the spelling of the source header. |
| `newbalanceOrig` | Origin balance after payment. Keep in staging only. |
| `nameDest` | Destination account from the same account table. |
| `oldbalanceDest` | Destination balance before payment. Preserve the source value in staging. Treat merchant balances as unavailable in core by storing NULL. |
| `newbalanceDest` | Destination balance after payment. Keep in staging only. |
| `isFraud` | 0 or 1. Copy to the isolated label table for evaluation. |
| `isFlaggedFraud` | 0 or 1. Keep the simulator's rule outcome in staging. |

Balances follow the same decimal rules as amounts. Scientific notation is accepted when it represents exact cents. Blank values, fractional cents, non-finite numbers and values outside the database range fail validation. Account IDs are case-sensitive, start with an ASCII letter, and contain up to 64 letters, digits, underscores or hyphens. The prefixes C and M imply customer and merchant respectively. Other valid prefixes map to UNKNOWN. An account ID identifies a simulator account and cannot establish real-world identity.

The original CSV provides the raw bytes for accepted rows. Staging stores typed values. Keep the CSV and its checksum together. The file contract is one event per physical line with the 11 columns above in that order. An invalid line goes to quarantine on an ordinary load. A broken header, a backwards time step, a changed checksum, a failed full-release check or a database error aborts the data transaction. The full-release workflow requires zero rejects.

## How a batch becomes financial records

1. The [loader](../src/fraud_platform/ingestion/loader.py) creates an audit record, hashes the file and takes a transaction-scoped advisory lock. Only one PaySim writer can choose the next source row at a time. The largest successful prefix for that hash determines which rows already exist. A different file cannot share this database once accepted rows exist.
2. Python validates at most 25,000 records per batch and sends valid new rows and invalid records through separate COPY streams. The ordinal never changes when a line is rejected. Distinct source rows with identical values remain distinct payments.
3. [Account extraction](../src/fraud_platform/ingestion/sql/accounts.sql) reads the current range once into a common table expression. UNION ALL combines the two account columns. GROUP BY and MIN reduce each identifier to its first observed step. ON CONFLICT preserves a single account and its earliest step across batches.
4. [Transaction loading](../src/fraud_platform/ingestion/sql/transactions.sql) joins the account table twice, once per payment role. RETURNING pairs each generated transaction ID with its source row. The label insert joins on that pair, avoiding any assumption about insert order. The number of inserted labels must equal the accepted batch size.
5. [Reconciliation](../src/fraud_platform/ingestion/sql/reconcile.sql) uses left joins to make missing transactions and labels visible. It compares counts and fraud values with the validated prefix and checks this run's quarantine count. Immediate foreign keys reject invalid account references. The data and success status commit together.

A failed attempt rolls back the entire new load, including that run's quarantine, and records FAILED separately. A disconnected process can leave a RUNNING record. Check the database and retry the same file after the writer has stopped. Only successful prefixes participate in retries. Identity values can have gaps after a rollback. Use source rows and counts for verification. Alembic refuses to drop populated WP2 tables.

## Query design

The four initial B-tree indexes cover origin and step, destination and step, step alone, and transaction type and step. The account-leading indexes support an equality lookup followed by an hour range. A step-leading index also supports ranges across all accounts. Each index costs write time and storage. The [WP3 benchmark](wp3-validation.md) compares plans on disposable copies of the loaded payments.

**SQL exercise.** Use `make sql` to find how many payments are observable before step 2, then count distinct origin and destination accounts together. Predict whether summing the two distinct counts will double-count some accounts.

<details>
<summary>Check the result</summary>

```sql
WITH history AS (
    SELECT origin_account_id, destination_account_id
    FROM core.transactions
    WHERE step < 2
), participants AS (
    SELECT origin_account_id FROM history
    UNION
    SELECT destination_account_id FROM history
)
SELECT (SELECT count(*) FROM history) AS payments,
       (SELECT count(*) FROM participants) AS accounts;
```

The first hour has 2,708 payments and 4,341 distinct accounts. UNION removes duplicate IDs across both roles. The strict cutoff excludes the current hour, since row order cannot establish which events within that hour were visible.

</details>
