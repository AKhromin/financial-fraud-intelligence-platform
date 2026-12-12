# WP7 · Validation record

**12 December 2026 · Application checks, local Docker Compose run and browser walkthrough passed.**

[Dashboard walkthrough](investigations.md) · [Scoring and replay](backend.md) · [Model monitoring](lifecycle.md)

## Checks performed

- `make check` passed Ruff, formatting, strict mypy and 135 Python unit tests in an isolated Python 3.12.13 environment with cached dependencies. The 25 integration tests are selected by the separate Compose job.
- A clean locked npm install, TypeScript check, production bundle and five frontend tests passed. The tests cover account cutoffs, exact decimal formatting, filtered cursors, prediction-specific links, contributions and graph rendering.
- The offline Alembic plan and Compose configuration validated. PostgreSQL 17.5 in PGlite applied the full migration chain, downgraded an empty database and reapplied it. With a recorded case, the downgrade guard refused removal.
- The embedded exercise used a subprocess adapter and FastAPI in-process with the restricted API role. It exercised the three new HTTP integration scenarios and separately checked denied access to labels and modification of case evidence and history. Checks included current and future exclusion, manual/replay isolation, two-way connections, graph bounds, tied scores across pages, case rollback, immutable snapshots, conflict detection and reopening.

## Replay and analyst walkthrough

The embedded database used a 4,138-payment PaySim subset containing the 865 step-601 rows and selected earlier and later account activity. The pinned WP4 policy scored all 865 payments. The overview counted 855 low-risk and 10 critical predictions, including five cash-out and five transfer alerts. The ten alerts appeared exactly once across three risk-ordered pages with a page size of four.

An independent DuckDB scan of all 6,362,620 CSV rows checked the ten alert recipients at the exclusive step-601 cutoff. Their combined history contained 41 payments. Five recipients had no earlier activity. For each recipient, payment counts, sent and received amounts, default network membership, directions, edge counts, totals and first and last steps matched the embedded queries. The dashboard smoke checks also passed against local build files and the in-process API.

A DOM simulation ran the compiled React bundle against FastAPI using the embedded database. It opened the highest-priority alert, expanded 34 model terms, submitted an alert review, linked two alerts to a case, captured historical evidence and recorded an inconclusive outcome. It also navigated the recipient network, paged and searched transactions, opened a specific prediction and displayed a matching WP6 monitoring report. A concurrent edit produced HTTP 409 and an on-screen conflict message. Test cases were confined to the disposable database.

## Local Docker Compose run

The local `make wp7` run brought both the application and test databases to `0006_investigations`. Ruff, formatting and mypy passed. All 160 Python tests passed in 5.81 seconds, including 25 integration tests. The frontend image built the production bundle and passed all five frontend tests.

The run prepared replay keys for 6,362,620 payments. Replaying step 601 reused all 865 stored predictions with zero retries and no new predictions. The replay verified the feature vectors, probabilities and scores, including 10 alerts with explanations. The read-only dashboard check verified the frontend assets, API readiness, model version, alert ordering, explanations, account history, networks and case listing through Nginx.

All six tabs loaded in the [local dashboard](http://127.0.0.1:3000). The overview showed 855 low-risk predictions, 10 critical alerts and zero active cases. Following alert AL-6 to its recipient showed five earlier payments and four incoming links under the default four-neighbour limit. Models & health showed zero scoring errors and the WP6 drift warnings for amount and transaction type. The live walkthrough left alerts and cases unchanged. See the [review steps](investigations.md#review-a-payment) to exercise the workflow.
