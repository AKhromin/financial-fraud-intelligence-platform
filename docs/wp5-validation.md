# WP5 · Replay validation

**The local Docker Compose run passed on 12 December 2026.** Both databases reached `0004_scoring`. Ruff, formatting and strict mypy passed. Pytest passed all 124 tests in 4.46 seconds, including 105 unit tests and 19 PostgreSQL integration tests. The API passed its readiness check.

The replay worker submitted the **865 held-out payments in step 601** over HTTP against the full 6,362,620-payment PaySim database. All 865 predictions were new. The independent check verified the encoded inputs against WP3 and compared the model version, probability, risk score and alert decision with WP4. Ten payments crossed the frozen threshold, each with a TreeSHAP explanation.

[Compose run record](benchmarks/wp5-compose.json) · [Embedded run record](benchmarks/wp5-embedded.json) · [API and replay guide](backend.md) · [WP4 results](wp4-validation.md)

## Timing and conditions

| Measurement | Docker Compose | Embedded PostgreSQL |
| --- | ---: | ---: |
| First-time predictions | 865 | 865 |
| Retries during timing | 0 | 0 |
| Elapsed time | 5.353 s | 6.638 s |
| Throughput including checkpoints | 161.58 payments/s | 130.32 payments/s |
| Median / p95 request time | 5.229 / 6.891 ms | 6.906 / 8.686 ms |
| Median / p95 model time | 0.126 / 0.172 ms | 0.118 / 0.175 ms |

The Compose run used Linux containers, Python 3.12.16, PostgreSQL 17, Uvicorn and the FastAPI service with its psycopg connection pool. The worker kept one request in flight with no rate cap. The model was `wp4-911786e1f4bda9dd` with one native thread. This window met the provisional targets of 100 payments per second, median request latency below 100 ms and p95 below 250 ms. The measurement covers one simulation hour on synthetic data. It does not establish sustained capacity, concurrent performance or accuracy on real payments.

Each request measurement starts before submission and ends after validating the acknowledgement. It includes SQL, encoding, scoring, rule evaluation, conditional explanation, commit and response processing. Model time covers native prediction and calibration. Throughput includes writing a checkpoint after each acknowledgement. Startup, input preparation and independent verification are outside the timed interval. The worker reports nearest-rank p95.

## Embedded comparison

The separate in-process check matched all 34 encoded inputs for every payment, including missing values. The largest absolute probability difference was zero. The two runs used different data volumes and transports, so their timing difference cannot isolate the effect of Docker.

The run used macOS on ARM64, Python 3.12.13, the pinned LightGBM model `wp4-911786e1f4bda9dd`, one native model thread, one in-flight request and no rate cap. The client invoked the FastAPI app in process. A local subprocess adapter executed the parameterised SQL against PostgreSQL 17.5 in PGlite. The test database contained 4,138 PaySim rows selected from the full CSV. It included payments sent or received by the step-601 senders and receipts of their destinations across the whole timeline, including 43 later rows. Only pre-payment fields from the source were needed. Outcomes in the temporary fixture used placeholders.

## Embedded checks and recovery

- The [online feature query](../migrations/sql/0004/online_features.sql) matched WP3 on a separate 15-payment timeline with window boundaries, repeated accounts and reciprocal payments. Changing same-hour and future amounts, labels and post-payment balances left the earlier features unchanged.
- The step-601 run recorded 865 rule hits. All payments were to previously unseen sender–recipient pairs. Only the model cutoff created alerts.
- Repeating the first ten payments, pausing and resuming for five more returned 15 stored decisions. The database still contained 865 predictions and 10 alerts. A review recorded the change from OPEN to IN_REVIEW.
- Embedded checks exercised upgrade, downgrade and re-upgrade, restricted login permissions, separation of manual and replay history, cursor pagination, conflicting payloads and rollback after an injected failure. The embedded adapter does not exercise psycopg's native transport.
- `make check` passed lint, formatting, strict types and 105 unit tests in an isolated Python 3.12 environment with the locked versions. Compose configuration validation passed.

## Reproducing the Compose run

Run `make wp5` with Docker Desktop, the existing WP2 volume and WP3/WP4 outputs. It runs `make verify`, starts the API, replays step 601 and calls the [verification job](../src/fraud_platform/replay/verify.py). The job checks the import fingerprint and compares all 865 stored decisions, features and versions with the offline files. It allows small numerical differences in probability and score across platforms and requires identical alert decisions. A successful run prints the verified counts. The JSON report appears under `artifacts/wp5/replay/acceptance/`. Use the first run's new predictions for throughput comparisons. Repeating the window measures idempotent lookups.

The [CI workflow](../.github/workflows/ci.yml) also creates a disposable four-payment fixture and a tiny trained booster with a zero threshold. It exercises real HTTP twice and requires exactly four predictions and four alerts after both runs. Its purpose is to test wiring and retries independently of the private PaySim files.
