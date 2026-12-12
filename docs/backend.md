# WP5 · Scoring payments and replaying PaySim

WP5 applies the frozen [WP4 research policy](model-card.md) to one payment at a time. It records what the model saw, why a rule fired and which alerts an analyst reviewed. It makes no payment decisions. All examples use synthetic data.

## Start the local demonstration

With Docker Desktop running, use `make wp5` in the project root. A fresh checkout needs the [full WP2 import, WP3 snapshot and WP4 training run](../README.md) first. Existing volumes retain their accounts, payments and labels. The credential helper adds a separate API password to an older local `.env`.

Before the first deployment, `make wp5` and `make api` explicitly enable the WP5 demo. The default version is `wp4-911786e1f4bda9dd`. Set `FFIP_MODEL_VERSION` to a trusted candidate's exact version to select the latest matching local run. The loader verifies the native model digest, feature order, calibration and threshold. Once a [WP6 deployment](lifecycle.md) exists, it takes precedence. Use `make serve` to restart it. Match the offline verification pin to the deployed version when repeating the WP5 acceptance check.

1. `make verify` builds the worker and checks images, applies migrations through `0006_investigations` to PostgreSQL and runs the demo and tests. Tests use a separate temporary database.
2. The offline `prepare-api` container verifies the WP3 snapshot fingerprint and copies only the pinned model and policy to `artifacts/wp5/model/`. It extracts just the step and source row into `artifacts/wp5/input/keys.parquet`. This keeps labels, precomputed features and offline predictions out of both runtime containers.
3. The API starts on [127.0.0.1:8000](http://127.0.0.1:8000/docs). Set `FFIP_API_PORT` if the host port is busy. The replay container connects to `api:8000` over the Compose network. It has no database credentials. PostgreSQL publishes no host port.
4. The worker sends all 865 payments from step 601 in order without a rate cap. A separate verification job checks the stored results against WP3 and WP4. See the [acceptance checks and measurements](wp5-validation.md).

`make api` runs migrations and starts the API without the suite or replay. `make down` stops the services and retains the volume. Use `docker compose logs --tail 80 api` to diagnose readiness failures. Request logs include the route template, status and elapsed time. They omit request bodies.

## Submit a payment

The [interactive documentation](http://127.0.0.1:8000/docs) and [OpenAPI schema](http://127.0.0.1:8000/openapi.json) describe the request fields. Send exact decimal strings or whole units. The API rejects floating-point JSON amounts, fractional cents, negative balances, unknown properties, outcome fields and labels. Omit merchant balances because PaySim does not report them reliably.

```sh
curl -fsS http://127.0.0.1:8000/api/v1/transactions \
  -H 'Content-Type: application/json' \
  -d '{
    "external_transaction_id": "example-1",
    "step": 601,
    "transaction_type": "TRANSFER",
    "origin_account_id": "C123456",
    "destination_account_id": "C789012",
    "amount": "12500.00",
    "origin_balance_before": "15000.00"
  }'
```

The response includes a transaction ID, prediction ID, model version, calibrated probability, risk score, level, rule names, any alert ID and the model's inference time. `reused` identifies an existing decision. On a retry, `alert_created` describes the original decision. It remains true even if an analyst has since closed that alert.

| Route | Result |
| --- | --- |
| `GET /health` and `GET /ready` | Process health, then model, feature functions, prediction table and rule readiness |
| `GET /api/v1/models/current` | Pinned policy, deployment mode and experiment lineage when registered |
| `POST /api/v1/transactions` | Score a manual submission in the `api` context |
| `POST /api/v1/replay` | Score an imported payment using only its source row, step and expected model version |
| `GET /api/v1/transactions` | Prediction history filtered by `step` and `context` |
| `GET /api/v1/transactions/{id}` | Payment and latest prediction, including the input snapshot and evidence |
| `GET /api/v1/alerts` | Alerts filtered by `status` and `context` |
| `GET /api/v1/alerts/{id}` | Policy, model contributions, rule evidence and review history |
| `PATCH /api/v1/alerts/{id}` | Change status and append a review in one transaction |
| `GET /api/v1/metrics` | Historical counts and inference latency plus recent scoring throughput, errors and database timings |

See the [investigation API](investigations.md#api-and-history-semantics) for WP7 search, sorting, prediction selection, historical networks and case review. Both lists accept `limit` from 1 to 100. Pass the returned `next_cursor` as `after` with the same filters until the cursor is null. The keys are prediction ID for the transaction list and alert ID for the queue. Error responses have `error.code` and `error.message`. The API returns 422 for invalid input, 404 for a missing record, 409 for conflicting facts or policy versions and 503 for an unavailable model or database.

To review an alert, replace `1` with an ID returned by the queue. Supported states are `OPEN`, `IN_REVIEW` and `CLOSED`. Repeating the same state leaves the audit history unchanged.

```sh
curl -fsS 'http://127.0.0.1:8000/api/v1/alerts?status=OPEN&limit=5'
curl -fsS -X PATCH http://127.0.0.1:8000/api/v1/alerts/1 \
  -H 'Content-Type: application/json' \
  -d '{"status":"IN_REVIEW","reviewer":"demo","note":"Checking the opening balance."}'
```

The reviewer is self-reported. There is no authentication or authorisation layer for users. Keep the API local.

## Why the online query uses completed steps

The [WP3 view](analytics.md) evaluates an entire timeline. The [online SQL function](../migrations/sql/0004/online_features.sql) instead looks up one payment and probes the origin and destination indexes. It aggregates outgoing activity, incoming activity and receipts by the destination independently so that a sender with three payments and two receipts contributes three payments and two receipts.

At step `s`, all history satisfies `step < s`. The 24-hour window includes `s - 24` through `s - 1`. Prior counterparties, reciprocal edges, account age and recency use the same upper bound. A zero or missing denominator yields a missing ratio. Incoming activity alone can establish an account's age. Source row IDs order the worker within an hour and never enter the model.

- **Replay** reads earlier imported PaySim facts. Starting at step 601 still includes the history through step 600. Each payment already exists in WP2, so a replay never appends it a second time to that history.
- **Manual submissions** also include previously committed manual payments from earlier hours. Submit these in time order if building a scenario. A late arrival never rewrites an existing feature snapshot. Manual submissions cannot change a replay result.

The API login can execute two narrowly scoped scoring functions and two WP7 historical account functions with fixed search paths. It cannot select the base transaction tables, staging data, offline feature view or labels. The [replay lookup](../migrations/sql/0004/replay_payment.sql) requires the exact step and source key. Only the requested payment's pre-payment facts reach the scorer.

## How evidence and retries work

The [service](../src/fraud_platform/api/service.py) takes a PostgreSQL transaction-scoped advisory lock on the context and external ID. After any concurrent writer finishes, the service reads the stored facts. A conflicting payload fails. A retry for the same model returns its existing decision. The database also enforces uniqueness on transaction, version and context.

The [scorer](../src/fraud_platform/api/scoring.py) maps the 30 raw inputs to WP4's ordered float32 columns. The saved sigmoid turns the margin into a probability. PostgreSQL computes `risk_score = 100 × probability`. Only the saved probability cutoff creates an alert. A null cutoff disables alerts. Above or at the cutoff, 0.8 separates HIGH from CRITICAL. Below it, 0.2 separates LOW from MODERATE. These two display bands have no effect on the decision.

Each alert stores the signed TreeSHAP contributions, the base value and the raw margin. Contributions explain model behaviour in margin units. The [seeded rules](../migrations/sql/0004/storage.sql) separately check the amount z-score, sender frequency, unfamiliar recipients, recipient activity and reciprocal connections. A first-ever sender can trigger NEW_COUNTERPARTY, so this rule alone offers little evidence. To change a rule, insert a higher version of the same rule ID as the database owner. Its feature must be numeric or Boolean. The highest version applies to new scores, including an explicit disabled version. Each prediction records which versions were considered. A hit links to the versioned description and severity and stores the observed value, limit and timestamp.

Scoring uses one transaction for payment, model metadata, prediction, rule hits and any alert. An error rolls back every write. A lost HTTP response can safely be retried. FastAPI uses a bounded SQLAlchemy pool with psycopg. A lock protects calls to the shared native booster. The single replay worker keeps one request in flight at a time.

## Pause and resume

```sh
make replay REPLAY_ARGS="--start-step 602 --end-step 608 --transactions-per-second 25 --limit 50"
make replay REPLAY_ARGS="--start-step 602 --end-step 608 --transactions-per-second 25"
```

The first invocation pauses after 50 acknowledgements. The second continues from the next key. Ctrl-C requests a pause after the current request. The worker writes an atomic checkpoint after every acknowledgement, validates the source, range and model on resume, and retries transport errors or HTTP 429, 502, 503 and 504 with exponential backoff. The default is three retries. A changed model during a run stops the worker.

Default replay is step 601 at up to 100 payments per second. Set `--transactions-per-second 0` for uncapped replay. Use `--restart` to start the window again, including after replacing the database. Only one worker should write a given checkpoint. Reports and checkpoints live under `artifacts/wp5/replay/`. `make wp5` uses a separate `acceptance/` directory. Each report covers that invocation only. A repeated replay can consist entirely of cached results, which are excluded from the model-only timings.

WP4 held out steps 601–743. You can replay earlier windows to study behaviour, but the model used those periods during development.
