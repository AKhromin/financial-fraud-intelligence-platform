# WP6 · Tracking, approval and monitoring

FFIP uses synthetic PaySim data for research. Approval authorises a particular model for the local demonstration only. An alert has no effect on a payment.

## Run the checks

With the WP2 import, original CSV, WP3 snapshot and saved WP4 run in place, start Docker Desktop and run `make wp6`. The first run builds a separate tracking image. It preserves existing passwords, payments, models and alert reviews. A fresh checkout needs `make wp2`, `make wp3` and `make wp4` first.

1. The [WP5 replay](backend.md) checks the software and database, starts the API and scores step 601. Previously stored decisions are reused.
2. The [tracking setup](../docker/mlflow.sql) creates a separate database and login on the existing PostgreSQL cluster. Open [MLflow](http://127.0.0.1:5001) and select the `ffip-paysim` experiment. Set `FFIP_MLFLOW_PORT` to change the host port.
3. The registration job rechecks the data, validation results and saved predictions. It logs a run, registers the policy and downloads the pinned files to verify their hashes. Each run has its own ID. Identical policies with the same source, snapshot and costs reuse the original registry entry.
4. The monitoring job checks the experiment link for all 865 step-601 decisions and writes two JSON reports in `artifacts/wp6/monitoring/`. Expect zero mature outcomes at step 601 and 865 at step 625. The [validation record](wp6-validation.md) explains the drift warnings.

This workflow leaves any approval and deployment decisions to the reviewer. On a machine with an approved deployment, set `FFIP_MODEL_VERSION` to its exact policy ID before running `make wp6`. The corresponding offline run must still be present.

## Track another experiment

| Command | Effect |
| --- | --- |
| `make tracking` | Start PostgreSQL and MLflow without training or replay. |
| `make register` | Revalidate the latest local run ending in the pinned WP4 ID and register it. |
| `make train-register` | Run the full chronological WP4 training and evaluation pipeline, then verify and register its output. |
| `make train-register TRAIN_ARGS="--rounds 80 --threads 6"` | Exercise a different training configuration. The default uses 120 rounds. |
| `make down` | Stop services. Retain the PostgreSQL and MLflow artefact volumes. |

Training starts with the immutable WP3 export. To regenerate the underlying SQL features after a data change, run the [WP3 workflow](analytics.md) first. Training runs the [WP4 selection, calibration, threshold and evaluation steps](machine-learning.md). The only configurable costs are the hypothetical false-positive and false-negative amounts, via `--fp-cost` and `--fn-cost`. Use the printed policy ID to select a new candidate.

The [validator](../src/fraud_platform/lifecycle/validation.py) independently checks the original CSV, schema, feature snapshot, split boundaries, fitted calibration, minimum-cost cutoff and held-out probabilities. The policy must have a positive calibration slope and a cutoff strictly between zero and one. On steps 553–600, average precision must exceed prevalence, Brier score must beat a constant prevalence forecast and cost must improve on sending no alerts. The holdout checks reproducibility. Its metrics do not select the model. Inspect calibration against the raw model as well. The [original WP4 candidate](model-card.md) had a worse Brier score after calibration.

The [tracking client](../src/fraud_platform/lifecycle/tracking.py) logs the Git revision, local edit flag, installed Python source digest, dataset and feature digests, seed, splits, estimator parameters, class weighting, environment, calibration and selection and evaluation metrics. Files include the native booster and policy, SQL definitions, dependency lock, profile, model card, run report, confusion counts, precision–recall curve coordinates and drift reference. Raw payments and row-level predictions stay outside MLflow. A `revalidate` run records the code used for revalidation. Earlier WP4 outputs did not record their training commit. A `train` run records the revision used to train the candidate.

## Review and release

Check the candidate's MLflow results and model card before approving it. The following example selects the original WP4 model. Replace the reviewer value with your own identifier. Approval and promotion are separate actions.

```sh
make approve VERSION=wp4-911786e1f4bda9dd REVIEWER="your-name"
make promote VERSION=wp4-911786e1f4bda9dd REVIEWER="your-name"
curl -fsS http://127.0.0.1:8000/api/v1/models/current
```

The Make targets require a successful `make verify`. The [release job](../src/fraud_platform/lifecycle/registry.py) requires a finished run, the correct registry number and source, and SHA-256 matches for the model, policy and report. It repeats the policy checks before recording an action. Only an approved version can be promoted. The job stages the verified model and policy in a version-specific directory and updates the PostgreSQL history in a serialised transaction. The API mounts the releases read-only. Each deployment restarts the API and waits for readiness.

Use `make rollback REVIEWER="your-name"` after two distinct deployments to restore the immediately preceding approved policy. Rollback rechecks the registry and local files. A second rollback returns to the deployment just left. A rejected action leaves the active version unchanged. If a restart fails after a recorded change, inspect `docker compose logs --tail 80 api` and run `make serve` to retry the recorded deployment. An older process refuses new scores when it sees a changed deployment. It never silently switches to a demo model.

`make api` and `make wp5` enable a labelled `wp5_demo` mode before the first promotion. `make serve` requires an approved deployment. The [current policy](http://127.0.0.1:8000/api/v1/models/current) and transaction and alert details include experiment lineage. A WP5-only model has null lineage until registered. Registration links existing predictions by their content-based policy ID without rewriting them.

Inspect history and coverage with `make sql`.

```sql
SELECT action_id, action, model_version, actor, recorded_at
FROM audit.model_actions ORDER BY action_id;

SELECT p.model_version, l.registry_version, l.run_id,
       count(*) AS predictions, count(l.run_id) AS linked
FROM ml.predictions p LEFT JOIN ml.model_lineage l USING (model_version)
GROUP BY p.model_version, l.registry_version, l.run_id;
```

The API role can read lineage and the current deployment. It cannot read labels, issue approvals or change registry records. MLflow has its own login and persistent artefact volume. The local UI and API have no user authentication. Reviewer names are self-reported. Keep these services on loopback. The HTTP registry and PostgreSQL ledger have separate transactions, so a failed registration may leave an unused MLflow entry. Only entries recorded in the application database are eligible for approval.

## Monitor a replay

```sh
make monitor MONITOR_ARGS="--start 601 --end 601 --as-of 625 --delay 24"
make monitor MONITOR_ARGS="--as-of 625 --max-drift 0.15 --max-request-ms 200"
```

Use `--version` for a specific registered policy. Otherwise the monitor uses the WP4 pin. Each report covers stored replay predictions for one version and an inclusive step range. The observation clock must reach the last requested step. A label is available only once `payment_step + delay <= as_of`. The SQL join goes through the imported source key. Manual API submissions never contribute outcomes. Pending labels are excluded from precision, recall, Brier score, reliability bins and cost. These results remain null until the first outcomes mature.

The [drift calculation](../src/fraud_platform/monitoring/drift.py) compares fixed histograms against the 90,562 payments in steps 553–600. Total variation ranges from zero for identical distributions to one for disjoint distributions. The report includes the bin edges, counts, transaction type order, alert-rate change and warning thresholds. Inspect small samples and changes in hourly activity before drawing conclusions. Warnings never trigger retraining or promotion.

| Setting | Default | Interpretation |
| --- | ---: | --- |
| `--max-drift` | 0.10 | Total variation for amounts, types, sender and recipient activity, or probabilities |
| `--max-alert-change` | 0.02 | Absolute change in alert rate, equivalent to two percentage points |
| `--min-recall` | 0.90 | Applied only when mature positives exist |
| `--max-brier` | 0.01 | Mean squared probability error on mature outcomes |
| `--max-error-rate` | 0.01 | Fraction of scoring requests returning HTTP 4xx or 5xx |
| `--max-request-ms` | 250 | Server-side p95 scoring request time |
| `--max-database-ms` | 50 | p95 time to query the deployment record during scoring |
| `--min-throughput` | 0 | Minimum scoring requests per second, disabled by default |

The [API metrics](http://127.0.0.1:8000/api/v1/metrics) use the last 1,000 scoring requests in the current process, including retries, manual requests and cached responses. Throughput spans the first start to the last completion, including gaps. Restarting the API clears this window. This live snapshot is independent of the simulated replay hour. A missing or different active model produces an operations warning. The separate model timing comes from stored predictions for the selected window.
