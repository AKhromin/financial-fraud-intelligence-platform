# Financial Fraud Intelligence Platform · Portfolio material

[65-second demonstration](demo/ffip-investigation.mp4) · [Overview screenshot](demo/overview.png) · [Report screenshot](demo/report.png) · [Final evaluation](wp8-validation.md)

## Project description

I built FFIP to study how a fraud score becomes an investigation. PostgreSQL stores 6.36 million synthetic PaySim payments. A chronological experiment compares fraud models, and a FastAPI service replays payments using only information available before each decision. The dashboard lets an analyst follow an alert back to the original model inputs, inspect earlier account relationships and document a review. An optional local language model ranks cited findings for a second view.

## General software engineering CV

**Financial Fraud Intelligence Platform | Python, PostgreSQL, FastAPI, React, Docker**

- Built a containerised fraud research platform for 6.36 million synthetic transactions, combining point-in-time SQL features, explainable alerts and an investigation dashboard.
- Implemented idempotent replay and atomic prediction storage, scoring 865 new payments at 161.6 payments/s with 6.89 ms p95 request latency in a local single-client benchmark.
- Tested database access boundaries, case history and recovery through isolated PostgreSQL restores, with 183 Python tests and six frontend tests passing locally.

## Data science and machine learning CV

**Financial Fraud Intelligence Platform | LightGBM, XGBoost, DuckDB, MLflow**

- Compared baselines and boosted trees using chronological selection, calibration, threshold tuning and a separate 103,573-payment PaySim holdout.
- Measured simulator dependence through feature ablations. Removing balances reduced unweighted LightGBM selection average precision from 0.993 to 0.314.
- Evaluated a local Qwen ranker against a deterministic report on four human-reviewed synthetic scenarios. The two methods selected 9 and 7 of 12 reference priorities respectively, with all 37 cited findings retained by both.

## Quantitative development CV

**Financial Fraud Intelligence Platform | Python, SQL, PostgreSQL, Docker**

- Engineered point-in-time transaction analytics using window functions, recursive graph queries and reproducible Parquet exports across 6.36 million synthetic payments.
- Benchmarked PostgreSQL and DuckDB on four dataset sizes. A composite B-tree reduced a selective full-size account lookup from 222.4 ms to 0.073 ms median at a storage cost of 191 MiB.
- Separated model-only inference from HTTP latency in an 865-payment local replay, measuring 0.172 ms and 6.89 ms p95 respectively.

## Demonstration and interview guide

| Time | What to show | Point to explain |
| --- | --- | --- |
| 0:00 | Scoring overview and alert queue | The replay contains 865 payments from hour 601, a small window of the full dataset. |
| 0:07 | Alert 6 and TreeSHAP terms | The saved contribution signs refer to the raw margin. Calibration maps that margin to a probability. |
| 0:18 | Recipient network | Five prior receipts appear in the totals. The four-neighbour bound explains why only four incoming links are shown. |
| 0:24 | Opening a case | Linking freezes the alert evidence. Adding a recipient snapshot also preserves that view of history. |
| 0:30 | Fixed and AI reports | The model selects priorities. Expand a citation and locate a potentially conflicting signal in the full report. |
| 0:56 | Simulated reviewer outcome | The reviewer records an inconclusive result. The case keeps its history and never changes a simulator label. |

The recording shows a scripted demonstration on an isolated database copy. For a live walkthrough, follow the [report guide](reports.md#inspect-an-alert). Use the payment identifier if your alert numbers differ.

Keep the scope with the numbers. The [SQL benchmark](wp3-validation.md) measured one highly selective lookup. The [scoring benchmark](wp5-validation.md) used one local client. The [model results](wp4-validation.md) depend heavily on synthetic balances. The [priority study](wp8-validation.md) cannot establish better analyst decisions. FFIP has no live customer traffic, cloud deployment, automatic blocking or measured financial benefit.
