# WP2 · PaySim validation record

## Input profile

The reference release is [PaySim on Kaggle](https://www.kaggle.com/datasets/ealaxi/paysim1). These measurements come from the locally supplied, uncompressed CSV. The digest is a local fingerprint.

| Property | Observed value |
| --- | --- |
| File | `PS_20174392719_1491204439457_log.csv` |
| Bytes | 493,534,783 |
| SHA-256 | `16910f90577b0d981bf8ff289714510bb89bc71bff7d3f220f024e287e4eea6b` |
| Simulation hours | 1–743, all present in non-decreasing order |
| Data rows accepted / rejected | 6,362,620 / 0 |
| Fraud labels / simulator flags | 8,213 / 16 |
| Distinct account IDs across both roles | 9,073,900 |
| Customer / merchant IDs | 6,923,499 / 2,150,401 |

| Transaction type | Rows | Fraud labels | Simulator flags | Amount in simulated units |
| --- | ---: | ---: | ---: | ---: |
| CASH_IN | 1,399,284 | 0 | 0 | 236,367,391,912.46 |
| CASH_OUT | 2,237,500 | 4,116 | 0 | 394,412,995,224.49 |
| DEBIT | 41,432 | 0 | 0 | 227,199,221.28 |
| PAYMENT | 2,151,495 | 0 | 0 | 28,093,371,138.37 |
| TRANSFER | 532,909 | 4,097 | 16 | 485,291,987,263.17 |
| **Total** | **6,362,620** | **8,213** | **16** | **1,144,392,944,759.77** |

Run `make inspect` to recompute the source totals. An independent CSV pass summed amounts using decimal arithmetic and combined both identifier columns with an external unique sort. Comparing both roles together avoids counting an account twice when it both sends and receives payments.

## Database checks

Run `make wp2` with the CSV in place. On a fresh database, expect the following results. A database with a previous successful load reuses its existing rows.

| Import | Source rows checked | New transactions | Existing transactions |
| --- | ---: | ---: | ---: |
| First complete hour | 2,708 | 2,708 | 0 |
| Same hour again | 2,708 | 0 | 2,708 |
| Extend to full file | 6,362,620 | 6,359,912 | 2,708 |
| Optional full retry | 6,362,620 | 0 | 6,362,620 |

The first hour contains 16 fraud labels and 4,341 accounts. Its transactions sum to 285,429,181.15. The simulator raised no flags during this hour.

[The report](../sql/ingestion/verify.sql) gives per-run timings, new rows per second, counts, rejections, and table and index sizes. [The acceptance check](../sql/ingestion/acceptance.sql) fails on missing rows or labels, mismatched amounts or balances, or incorrect account and release totals. Use `make report` and `make check-data` to repeat them against the persistent database.

The automated suite uses invented transactions so CI does not need the CSV. It exercises malformed inputs, scientific notation, missing labels, rollback, retries and source changes. The data dictionary and recovery procedure are in the [import guide](database.md).


## Docker Compose verification on 12 December 2026

On a fresh persistent volume, the first hour inserted 2,708 payments. Its retry inserted zero. The full import reused those payments and added 6,359,912 in 776.189 seconds, about 8,194 new rows per second. PostgreSQL reported 4,031 MB for the database. All three audit records showed `SUCCEEDED`.

The final counts matched across staging, transactions and labels. All 6,362,620 payments reconciled, with 8,213 fraud labels, 16 simulator flags, zero label mismatches and zero rejected rows. The acceptance check verified the account counts and total amount.

## Embedded verification on 11 December 2026

A temporary, disk-backed PostgreSQL 17.5 instance (PGlite) loaded the original file. It ran the Alembic SQL and Python batch loader through a local adapter that supplied PostgreSQL COPY with a file buffer. The first hour loaded once and added zero rows on retry. Extending that prefix added 6,359,912 transactions. SQL returned 6,362,620 transactions, 9,073,900 accounts, 8,213 fraud labels and zero rejected rows. All five amount totals matched the independent CSV profile. A second full run with `--expect-repeat` revalidated all 6,362,620 rows in 46.348 seconds and inserted zero transactions.

| Embedded measurement | Result |
| --- | ---: |
| Full extension, including validation and reconciliation | 469.542 s |
| Newly inserted rows per second | 13,545 |
| Database size after extension | 4,227,129,871 bytes (3.94 GiB) |
| Indexes across the six WP2 tables | 1.64 GiB |

PostgreSQL's database size excludes the write-ahead log and temporary workspace. This test used a local WebAssembly engine with 256 MiB shared buffers, 32 MiB work memory and an increased checkpoint interval. The measurements only describe this run. The persistent Docker volume has its own storage and performance characteristics. Use `make wp2` to populate it with psycopg and record its own timings.
