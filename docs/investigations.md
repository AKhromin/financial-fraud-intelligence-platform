# WP7 · Investigating scored payments

## Start the dashboard

With Docker Desktop running and the WP6 project already on disk, run `make wp7` from the repository root. Then open [FFIP](http://127.0.0.1:3000). The first build downloads the Node and Nginx images and installs the packages pinned in [package-lock.json](../frontend/package-lock.json). No host Node installation is needed.

The command runs the WP5 verification, migrates to the current head (including `0006_investigations`), starts FastAPI and replays the 865 step-601 payments. Existing predictions for the same policy are reused. It then builds and tests the dashboard, starts it and makes read-only requests through the proxy. It leaves existing reviews and cases intact. It never trains, registers, promotes or rolls back a policy. As in WP5, an approved deployment takes precedence over the research model. The replay pin must match the deployed policy for verification.

| Command | Use |
| --- | --- |
| `make dashboard` | Migrate and start the API and dashboard using existing scores, without replay. |
| `make frontend` | Rebuild and restart only the dashboard while the WP7 API is running. |
| `make check-dashboard` | Check the web assets and proxied data. At least one stored alert is required. |
| `make down` | Stop the services and keep the database and cases. |

If port 3000 is busy, use `FFIP_DASHBOARD_PORT=3001 make wp7` and open [port 3001](http://127.0.0.1:3001). Use the same environment variable for later checks. To inspect a failed startup, run `docker compose logs --tail 80 api frontend` and check [API readiness](http://127.0.0.1:8000/ready). A fresh checkout needs the [earlier data and model steps](../README.md#import-paysim) first.

## Review a payment

1. **Overview** shows distinct scored transactions, prediction counts, open alerts, active cases and inference latency. A payment evaluated by two policies has two predictions. The charts count predictions across policies and sources. Select a risk band, type or step to open the filtered results. The activity view covers the latest 24 scored steps or all types. Use **Refresh** for new data.
2. **Alert queue** starts with the highest calibrated scores. Select an alert ID. The original probability, threshold, policy, feature snapshot and signed TreeSHAP terms belong to that prediction. Terms add to the model's base value to produce the raw margin, before calibration. Rule hits show the rule version, observation and minimum independently. A non-alerted prediction has no saved TreeSHAP explanation.
3. **Accounts** opens from either party. The cutoff is the selected payment's step. On the reference replay, try the recipient of `paysim-6259530` at step 601. A first-time sender may have no earlier payments. Select a numbered node or use the account selector to see incoming and outgoing links. Follow **Explore this account** to centre the graph on that account at the same cutoff.
4. Return to the alert. Choose **In review**, enter the reviewer and findings, and save. **Create case** saves the alert, optionally with an account snapshot. Enter a title, reviewer and reason. These are real writes to the local database.
5. **Investigations** shows cases, linked alerts and a timeline. Add findings, link additional numeric alert IDs or capture another account. To close, choose **Suspicious**, **False positive** or **Inconclusive** and record the rationale. Reopening clears the current outcome and preserves the previous decision in history. Alert status and case status are independent because one alert can participate in multiple cases.
6. **Models & health** shows the loaded policy, experiment linkage, available delayed performance, calibration, drift and recent service statistics. The API selects the highest simulated clock among WP6 reports matching the model, run and registry version, using modification time to break ties. Without a matching report the page indicates this. Live request statistics reset when the API restarts.

For the cited draft and optional AI ranking, open the [WP8 report guide](reports.md).

Reviewer names are self-reported. An outcome is an analyst judgement. It never updates the simulator labels, changes the model or blocks a payment. Use only synthetic data and keep the service local.

## API and history semantics

The [interactive documentation](http://127.0.0.1:8000/docs) includes the request schemas. All routes below use the `/api/v1` prefix.

| Route | Contract |
| --- | --- |
| `GET /overview` | Aggregate risk, activity and workload counts. `/metrics` supplies distinct transaction counts and timings. |
| `GET /transactions`, `GET /alerts` | Filter by `q`, `context`, `step`, `risk` and `transaction_type`. Alerts also accept `status`. Search matches literal case-insensitive substrings of external payment and account IDs, or exact internal transaction and alert numbers. |
| `GET /transactions/{id}` | Supply `prediction_id` for an exact decision. Omitting it selects the latest prediction. |
| `GET /accounts/{id}` | Payment totals, distinct senders and recipients, first and last observed steps. |
| `GET /accounts/{id}/activity` | Newest completed steps first. Use `limit` and the returned `next_offset` as `offset`. |
| `GET /accounts/{id}/network` | A directed subgraph, with `hops` of 1–2 and `fanout` of 1–6. Defaults are 2 and 4. |
| `GET /cases` | Newest IDs first. Optional `status` and `alert_id` filters. |
| `POST /cases/{id}/analyse` | [WP8 read-only report](reports.md#api-contract) for one linked alert at the current revision. |
| `POST /cases`, `GET /cases/{id}`, `PATCH /cases/{id}` | Open, read or revise a case. Case details include the complete history and evidence. |

Transaction and alert lists preserve the original `sort=id` ascending order by default. Use `recent` for descending IDs, `risk` for highest probability or `amount` for largest payment. Equal values use descending ID. Send `next_cursor` as `after` with the same filters and order. The cursor identifies an immutable sort value even after an alert changes status. Case lists also use ID cursors. List limits are 1–100.

All account routes require a non-negative `before_step`. Only payments with `step < before_step` count. The default `context=replay` reads imported facts once. The `api` context also includes earlier manual submissions. Within an hour, display ordering does not imply an event sequence. A self-payment appears once in activity and counts on both sides of the totals. It creates no relationship to another account. An unseen ID returns empty history and an isolated root without revealing later activity.

The [SQL functions](../migrations/sql/0006/accounts.sql) use the account and step indexes. A recursive search follows both payment directions without revisiting an account on the same path. Each expansion ranks peers by payment count, latest step and then external ID. At most 43 accounts can be selected. SQL aggregates every directed link among these accounts, including reverse and cross-links. Edges preserve counts, totals and first and last steps.

[NetworkX](../src/fraud_platform/investigations/accounts.py) calculates shortest undirected distance, distinct incoming and outgoing neighbours, two-way links, directed unweighted betweenness and strongly connected components. Component numbers are local to this view. Bounded metrics can differ from full profile totals. PaySim supplies no reliable common-ownership or fraud-ring labels. These links alone establish neither.

## Evidence and write safety

An opening request requires a title, 1–20 distinct existing alert IDs, reviewer and note. An update requires the last read revision, target status, reviewer and note. Include an outcome only when closing. The following example attaches the recipient history to an existing alert. Substitute the alert ID and account from your own queue.

```json
{
  "title": "Review recipient activity",
  "alert_ids": [6],
  "reviewer": "demo",
  "note": "Compare earlier receipts with this cash-out.",
  "account_evidence": {"alert_id": 6, "account_id": "C359107555"}
}
```

The API captures a snapshot when an alert is linked. It derives account scope from a linked alert and accepts only its sender or recipient. The snapshot stores the profile, up to 20 most recent historical payments and the bounded graph. A late manual entry can affect a later lookup, while earlier snapshots and model inputs stay unchanged.

PostgreSQL locks the case before checking the revision. A stale edit or duplicate link returns HTTP 409. A missing alert returns 404. Invalid request fields return 422. History, links, evidence and the current case state commit together. The API role has no update or delete privileges on snapshots or history, no direct access to base PaySim tables or labels and no approval capability. The dashboard receives no database credentials. Its [Nginx configuration](../frontend/nginx.conf) proxies same-origin API requests on the Compose web network. The API mounts only aggregate WP6 monitoring files alongside its existing model mounts.
