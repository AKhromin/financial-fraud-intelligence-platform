# WP3 · SQL and historical features

For a payment in simulation hour 170, the previous 24 hours are **146 through 169**. A second payment in hour 170 cannot contribute to its history, even if it appeared earlier in the CSV. This convention applies to both payment roles, every relationship and every hop of the network search.

## Run the analysis

Start with a local PaySim CSV, uv and Docker Desktop. Run `make wp2` once on a fresh database. A repeat import recognises an existing release by its checksum. Then run `make wp3` from the project root. The full workflow runs tests, validates the database, prints descriptive reports, exports Parquet, checks it independently against the original file and records benchmarks. A failed check stops the workflow.

To study a smaller import, run `make ingest-sample`, then `make analytics` and `make features` separately. On a database containing just the first hour, every history count should be zero. The full-release checks require the complete dataset.

### SQL exercises

Try the questions in `make sql` before opening the corresponding examples. Paste an individual query into the prompt, or use `make analytics` to run the reports together. The rolling example is separate because it may scan the full history.

| Question | Query and method |
| --- | --- |
| How many fraud labels occur in each category? Which category has the highest rate? | [Transaction statistics](../sql/analytics/transaction_statistics.sql) uses a left join so missing labels remain visible. The denominator counts only observed labels. `ROLLUP` gives the release total. |
| How does prevalence change through the simulation? | [Time profile](../sql/analytics/time_profile.sql) groups steps into 24-hour blocks and ranks them by volume. The last block is short. |
| Which hours are busiest? | [Refresh](../sql/analytics/refresh.sql) rebuilds a small materialised view keyed by step and type. Refresh it after ingestion. The feature calculation reads core directly. |
| What is the gap between two active hours? | [Account activity](../sql/analytics/account_activity.sql) applies `lag` after grouping both roles by account and step. `UNION ALL` preserves repeated payments. |
| Is a recipient new to this sender? | [Counterparties](../sql/analytics/counterparties.sql) tests for the absence of a strictly earlier directed payment using `NOT EXISTS`. |
| How much history does a step-2 payment have? | [Rolling features](../sql/analytics/rolling_features.sql) filters the output after the windows have run. This can still scan millions of rows. |
| Who was reachable before step 2? | [Network queries](../sql/analytics/network_queries.sql) starts from a recipient chosen using only step 1. |

### How the windows work

The [feature view](../migrations/sql/0003/features_v1.sql) orders each account's transactions by integer hour. `RANGE BETWEEN 24 PRECEDING AND 1 PRECEDING` selects hours by their values. A frame measured in rows would give different answers whenever there are gaps or several payments in one hour. Applying the windows to individual payments also weights the mean and sample deviation by transaction, regardless of hourly volume.

`PARTITION BY origin_account_id` starts a separate history for each sender. A second partition by destination captures recipient activity. The unique source row links the two results. Two lateral subqueries aggregate the origin's prior incoming and outgoing relationships separately. Joining those raw sets directly would count each outgoing payment once for every incoming payment.

The account identifiers reflect simulator roles. In particular, the origin and destination of a cash-in event need not describe the economic direction of funds. Amounts below are unsigned simulated units.

## Feature contract

`analytics.features_v1` returns one row per accepted transaction. Use the fields in the manifest's `features` object for modelling. Keep `source_row_id` for alignment and `step` for chronological splitting. Neither belongs in the model input. Labels, flags, post-payment balances and account identifiers are absent. Ground truth stays in `ml.transaction_labels` for later evaluation.

| Field group | Definition |
| --- | --- |
| Current payment | Type, amount, natural log of one plus amount, two pre-payment balances, amount divided by the origin's nonzero balance and destination account type. A merchant's unavailable balance is null. |
| Origin as sender | Outgoing counts over 1, 24 and 168 hours, outgoing value over 24 hours and distinct recipients over 168 hours. |
| Origin behaviour | Mean, sample standard deviation, current amount z-score, cash-out share and transfer share use outgoing payments in the past 168 hours. |
| Origin as recipient | `incoming_amount_24h` sums earlier payments to the current origin over 24 hours. |
| Current destination | `recipient_incoming_count_1h`, `recipient_incoming_count_24h` and `recipient_incoming_amount_24h` cover all earlier senders to this destination in the stated window. |
| Time | Age measures hours since the origin was first observed in either role. Recency measures hours since the last completed activity in either role. Both are null for a new account. |
| Relationships | Prior directed pair count and new-recipient flag use all completed hours. In/out degree counts distinct counterparties of the origin. Weighted degrees sum the corresponding amounts. Reciprocity counts distinct other accounts with activity in both directions. |

An empty history gives zero for counts and totals. Undefined averages, ratios, gaps and z-scores stay null. A sample deviation needs at least two observations. A zero deviation makes the z-score undefined. Pre-payment balances can still reveal simulator mechanics. Evaluate them separately in WP4.

### Account neighbourhoods

`analytics.neighbourhood(root_id, cutoff, hops, fanout)` follows historical links in either direction. The [recursive CTE](../migrations/sql/0003/neighbourhood.sql) rejects revisiting a node on the current path and returns each other account at its shortest discovered distance. Each expansion selects at most 25 neighbours in stable external-ID order, with at most three hops. The defaults are 12 and two. These caps bound path growth. The database can still inspect many edges for a busy account. A truncated neighbourhood can miss shorter paths and cannot establish the size of a connected component, common ownership or a fraud ring.

## Reproduce a snapshot

The [exporter](../src/fraud_platform/analytics/snapshot.py) reads the source checksum, longest successful prefix, row count and feature view under a read-only, repeatable-read transaction. PostgreSQL streams rows ordered by source key through `COPY TO STDOUT`. DuckDB converts the temporary CSV with explicit types, including decimal amounts, into compressed Parquet. Readback checks the count, key order and missing keys. A temporary directory keeps partial files out of the final location.

A completed directory under `data/processed/v1-<source SHA-256>-<source rows>/` contains the Parquet file and a manifest with its hash, feature schema, keys, row count, hour range and DuckDB version. The prefix distinguishes sample and full runs of the same source. A matching rerun reuses the directory. Conflicting content raises an error and preserves the original. Use a new migration and feature version for changed definitions.

Run `make check-features` to compare a full export with the original file. For a different directory, pass `FOLDER=path/to/snapshot`. The [verifier](../src/fraud_platform/analytics/verify.py) checks both digests and uses CSV account names and independent joins to recalculate transaction facts, outgoing counts, 24-hour values, pair counts, novelty and recipient activity. It expects one accepted row per original record. The [fixture tests](../tests/integration/test_analytics.py) cover arithmetic, undefined statistics, graph limits, leakage, export and benchmark isolation.

See the [validation and benchmark record](wp3-validation.md) for measured results, hardware, plan interpretation and limits.
