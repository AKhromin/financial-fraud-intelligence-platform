# WP6 · Validation record

**12 December 2026 · `make wp6` passed locally, including all 138 tests, MLflow registration and both monitoring checks.**

[Commands and release procedure](lifecycle.md) · [Embedded measurements](benchmarks/wp6-embedded.json) · [WP5 replay](wp5-validation.md)

## Local Docker Compose run

- `make check` passed Ruff, formatting, strict mypy and 117 unit tests on Python 3.12.13. The successful Compose run on Python 3.12.16 passed all 138 tests in 4.88 seconds, including 21 PostgreSQL integration tests. Both databases reached `0005_lifecycle`. The replay reused all 865 stored decisions and verified their features, probabilities and scores, including 10 alerts with explanations.
- The first startup failed because SQLAlchemy tried to import `psycopg` while the MLflow image supplied `psycopg2`. With `postgresql+psycopg2` set explicitly, MLflow passed its health check and registered `wp4-911786e1f4bda9dd` as version 1 of `ffip-paysim`. The client verified the finished run, registry entry and downloaded file hashes. Approval and deployment were unchanged.
- The original 6,362,620-payment CSV and WP3 snapshot passed reconciliation. The registration check reproduced calibration, the minimum-cost threshold, validation metrics and all 103,573 held-out scores for the original 120-round model within the configured numerical tolerances.
- Both monitoring reports in `artifacts/wp6/monitoring/` linked all 865 predictions to run `ccf0b8e1a0c14354b65b490910a911ae`. The API recorded 865 requests with zero errors and a p95 request time of 2.23 ms. The replay worker acknowledged 321.02 payments per second with zero retries. These timings cover stored decisions. See [WP5](wp5-validation.md) for first-time scoring.

## Separate embedded checks

- A fresh run in a temporary directory trained and evaluated all candidates with 80 boosting rounds. It selected a distinct LightGBM policy, `wp4-e5a73285b491a97b`. Its purpose was to exercise registration and rollback with two real policies. The original WP4 outputs were preserved.
- The database exercise used PostgreSQL 17.5 in PGlite, a local subprocess adapter, an in-process FastAPI client and simulated MLflow HTTP responses. It exercised migration, downgrade and re-upgrade on an empty database. A 4,138-row PaySim subset retained the relevant sender and recipient histories, the original labels, all 865 payments in step 601 and 43 subsequent payments.
- All 865 stored decisions linked to the original model's experiment after registration. A promotion without approval failed. The test ledger then recorded approval and promotion of the original model, approval and promotion of the 80-round model and rollback to `wp4-911786e1f4bda9dd`. A stale process refused requests and a restarted API served the restored version. These actions occurred only in the temporary test database.

## Delayed outcomes and drift

The Docker run checked steps 601 and 625. The embedded run also checked step 624, the last hour before the labels became available.

| Simulated clock | Mature | Pending | Measurable outcomes |
| ---: | ---: | ---: | --- |
| 601 | 0 | 865 | None |
| 624 | 0 | 865 | None |
| 625 | 865 | 0 | 10 true alerts, 855 true negatives, zero false alerts or misses |

A separate four-payment fixture had two mature and two pending labels. Flipping only the pending labels left the partial report unchanged. The fully mature report reflected the changes. The API role could neither inspect the label table nor insert approval records.

The step-601 replay exceeded the default total variation limit of 0.10 for transaction amounts (0.284) and transaction types (0.281) compared with steps 553–600. Probability drift was 0.0059. The alert rate rose from 0.574% to 1.156%. These warnings compare one simulation hour with a 48-hour reference window. Check comparable hours and larger samples before attributing the difference to model deterioration. No warning changed a model.

The embedded API recorded 865 requests and zero HTTP errors. Its p95 request time was 8.76 ms and the p95 deployment lookup took 0.52 ms. Neither setup establishes production capacity.

## Reproduction and CI

Run `make wp6` on the existing WP5 project with Docker Desktop. Review `ffip-paysim` in [MLflow](http://127.0.0.1:5001), the [current model](http://127.0.0.1:8000/api/v1/models/current) and the reports in `artifacts/wp6/monitoring/`.

The [CI workflow](../.github/workflows/ci.yml) separately runs [two disposable registrations](../tests/registry_smoke.py) against the MLflow container, checks approval and rollback, restarts FastAPI and verifies partial label coverage. These checks run on GitHub after pushing the branch.
