# WP3 · PaySim findings and benchmark record

**12 December 2026** · The [feature guide](analytics.md) explains how to repeat this workflow. The two runs below used different PostgreSQL environments on Apple Silicon.

## Docker Compose verification

`make wp3` reached `0003_analytics` and passed all 74 tests, including 15 integration tests. The independent CSV check passed. The Parquet manifest matched the file's SHA-256 digest. The Docker and embedded files had different byte-level hashes, but their schemas and all 32 columns matched row by row across 6,362,620 unique source keys.

PostgreSQL 17.12 and DuckDB 1.4.4 returned identical results for both workloads at each size. Times below are median milliseconds over three repetitions after an initial execution. The first run did not control for a cold cache.

| Rows | Lookup PG | Lookup PG indexed | Lookup DuckDB | Group PG | Group PG indexed | Group DuckDB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 0.4369 | 0.0914 | 0.3112 | 1.0777 | 1.0815 | 0.5046 |
| 100,000 | 3.4629 | 0.0852 | 0.3355 | 9.7190 | 9.6691 | 2.9132 |
| 1,000,000 | 37.3600 | 0.1118 | 0.3569 | 121.0049 | 117.3245 | 30.3367 |
| 6,362,620 | 222.4245 | 0.0730 | 0.3351 | 749.9333 | 796.7999 | 162.0273 |

The full-size 24-hour lookup matched one row. PostgreSQL switched from a sequential scan to a B-tree index scan. The grouped query still needed all rows and used a sequential scan in both cases. The index cost 191.14 MiB and took 1.38 seconds to build on the temporary copy. Refreshing the hourly summary took 1.09 seconds.

The ARM64 container reported 14 logical CPUs. PostgreSQL used 128 MB shared buffers and 4 MB work memory. DuckDB used one thread and a 512 MB memory limit. Timings include client overhead for PostgreSQL and in-process execution for DuckDB. They describe these particular queries and configurations. Run `make benchmark` to save the full plans and samples under `artifacts/wp3/`.

## What the features can capture

The [reference CSV](wp2-validation.md) yielded 6,362,620 payments across 743 hours, 9,073,900 accounts, 8,213 positive labels and no rejections. The overall positive rate is **0.12908%**. Predicting the majority class would give 99.87% accuracy and find zero positive examples.

| Transaction type | Payments | Positive labels | Positive rate |
| --- | ---: | ---: | ---: |
| CASH_OUT | 2,237,500 | 4,116 | 0.18396% |
| PAYMENT | 2,151,495 | 0 | 0% |
| CASH_IN | 1,399,284 | 0 | 0% |
| TRANSFER | 532,909 | 4,097 | 0.76880% |
| DEBIT | 41,432 | 0 | 0% |

Cash-outs contain slightly more positive labels than transfers. A transfer has over four times the observed positive rate of a cash-out. This concentration makes transaction type a strong simulator baseline. The zero counts in the other three categories do not establish safety in real payments.

The busiest hour was step 19 with 51,352 payments. The first 24 hours had 574,255 payments and 271 positives. **All 272 payments in steps 721–743 were labelled positive.** A test set consisting only of those steps would lack negatives, making ROC AUC undefined. WP4 should report class counts and rates in each chronological partition and preserve whole hours.

## Snapshot verification

The v1 Parquet export contains 30 candidate inputs and two alignment columns, one unique row per accepted payment. The sum of amounts was 1,144,392,944,759.77 simulated units. The embedded run produced 166,222,689 bytes. Its file digest was `059c9832a99fe240c4f370b00613ceb1a7f27c24478fe85493e419c027d29734`. Treat this as a fingerprint of this run. Different exporters or builds can encode the same values differently.

- Only 5,558 payments had prior outgoing activity from the origin over seven days. Five had enough variation to define a seven-day z-score. Imputing the others as ordinary zero deviations would hide this missing history.
- 2,354,216 payments had prior receipts at the destination in the last 24 hours. These three recipient features provide considerably broader coverage. Predictive value still needs held-out evaluation.
- The independent DuckDB checks found zero differences in step, category, amount, the three outgoing counts, incoming and outgoing 24-hour amounts, pair history, novelty and the three recipient fields. The verifier uses the CSV names and direct joins. The feature view uses PostgreSQL account keys and windows.
- The 15-payment fixture tested lower boundaries, peer exclusion, future changes, changes to labels and simulator outcomes, received-only history, network depth and degree bounds, SQL examples, repeatable exports and benchmark cleanup. The WP3 migration upgraded, downgraded and upgraded again on a disposable database.

The earlier embedded validation used a local adapter to supply the importer with a file buffer and to stream query results in cursor batches. The Docker run used psycopg and PostgreSQL COPY.

## Earlier embedded benchmark

The [embedded measurement file](benchmarks/wp3-embedded.json) contains the timing samples and full-size plans for PostgreSQL 17.5 through PGlite and DuckDB 1.4.4. The following tables describe that run only.

Each run copies the first N accepted payments in source order into a temporary five-column PostgreSQL table. The benchmark exports that exact table to DuckDB. It times a 24-hour origin lookup ending just after the last sampled payment and an aggregate of count and value by type. A B-tree on `(origin_account_id, step)` is built only on the temporary copy. Queries must return identical rows across repetitions, engines and index conditions. The temporary table and index roll back after each size. All eight workload comparisons passed.

### Median elapsed time in milliseconds

Each cell is the median of three timed repetitions after one initial execution. The report separates the first execution. Creating the samples and reading the inputs can warm caches. No OS or database cache was flushed, so the first timing cannot establish cold-cache performance.

| Rows | Lookup PG | Lookup PG indexed | Lookup DuckDB | Group PG | Group PG indexed | Group DuckDB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 1.155 | 0.402 | 0.363 | 3.117 | 2.495 | 0.358 |
| 100,000 | 7.806 | 0.384 | 0.380 | 19.511 | 19.932 | 2.002 |
| 1,000,000 | 72.856 | 0.220 | 0.364 | 201.781 | 199.497 | 18.988 |
| 6,362,620 | 392.157 | 0.237 | 0.360 | 1,294.218 | 1,312.071 | 127.351 |

### Storage and preparation

| Rows | PostgreSQL table MiB | B-tree MiB | Build ms | PostgreSQL copy rows/s | DuckDB CSV rows/s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 1.00 | 0.32 | 6.58 | 1,018,927 | 1,070,205 |
| 100,000 | 7.50 | 3.03 | 34.97 | 2,219,904 | 1,193,907 |
| 1,000,000 | 71.50 | 30.06 | 335.59 | 2,156,518 | 1,209,979 |
| 6,362,620 | 454.50 | 191.14 | 2,637.58 | 2,200,436 | 1,199,918 |

PostgreSQL preparation measures `CREATE TEMP TABLE AS SELECT` from core. DuckDB preparation measures reading a local CSV into a table. The two rates describe different operations. Neither includes the complete WP2 ingestion pipeline. Refreshing the hourly materialised view took 1,504 ms and produced 2,729 step/type groups.

### Reading the execution plans

For the full lookup, the sequential scan examined 6,362,620 rows and filtered out 6,362,619. With the index, the equality condition selects the origin's key range and the step bounds narrow that range. The index scan returned a single row with four local buffer hits. The same index adds about 42% to the size of this five-column copy. The lookup is highly selective and illustrates why the WP2 account-leading indexes are useful. Results for heavily reused accounts can differ.

Both grouping plans used a sequential scan. Every row contributes to the aggregates and the index does not cover type and amount. The small timing difference gives no reason to expect this B-tree to accelerate that query.

### Measurement limits

The host exposed 14 logical CPUs. PGlite ran single-process WebAssembly with 256 MiB shared buffers and 64 MiB work memory. DuckDB ran natively, with one thread and a 512 MB memory limit. Peak client resident memory was about 638 MiB including DuckDB. This excludes the separate PostgreSQL process. The PostgreSQL timings include the local adapter round trip. The two engines had different runtimes and memory budgets, so these results only describe this setup. Re-run `make benchmark` under Compose before making claims about native PostgreSQL performance.
