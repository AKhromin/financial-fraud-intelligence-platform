# WP4 · PaySim research results

**12 December 2026 · Local Apple Silicon run**

[Method and commands](machine-learning.md) · [Notebook](../notebooks/wp4-eda.ipynb) · [Aggregate results](benchmarks/wp4-local.json) · [Model card](model-card.md)

The selected LightGBM model flagged **1,598 of 1,600** positive payments in the held-out period. None of the 101,973 negatives triggered an alert. The clearest explanation for this unusually high score is the simulator's balance pattern. In the test CSV, **1,550 positives and zero negatives** had an amount exactly equal to the sender's opening balance, including eight zero-value cash-outs. In the selection period, removing the three balance inputs lowered unweighted LightGBM's average precision from 0.993255 to 0.314216. These findings limit what this experiment can establish about real fraud.

## Time and prevalence

The [hourly profile](../notebooks/wp4-eda.ipynb) shows a large fall in volume late in the simulation. A split near 60/20/20 by time therefore puts 94.6% of payments into training. We kept complete days where possible, three separate two-day validation periods and a final test window that includes both classes. All 272 payments in steps 721–743 are positive. Evaluating just those steps would hide false positives.

| Period | Steps | Payments | Positives | Positive rate |
| --- | ---: | ---: | ---: | ---: |
| Training | 1–456 | 6,019,716 | 5,113 | 0.08494% |
| Selection | 457–504 | 44,320 | 508 | 1.14621% |
| Calibration | 505–552 | 104,449 | 472 | 0.45190% |
| Threshold | 553–600 | 90,562 | 520 | 0.57419% |
| Test | 601–743 | 103,573 | 1,600 | 1.54480% |

## What affected model selection?

The same 44,320 payments were scored by each candidate. AP is scikit-learn average precision. Counts below use the predefined rule cutoff of 0.75 or a diagnostic 0.5 for the other scores. None of these counts determined the final threshold.

| Model or experiment | AP | True positives | False positives | Misses |
| --- | ---: | ---: | ---: | ---: |
| Majority | 0.011462 | 0 | 0 | 508 |
| Rules | 0.686061 | 508 | 7,702 | 0 |
| Logistic regression | 0.732491 | 103 | 0 | 405 |
| Balanced logistic regression | 0.674831 | 508 | 3,229 | 0 |
| LightGBM, current payment with balances | 0.992160 | 402 | 2 | 106 |
| LightGBM, add behaviour | 0.993255 | 404 | 1 | 104 |
| LightGBM, add network features for full set | 0.993255 | 404 | 1 | 104 |
| LightGBM, full set less balances | 0.314216 | 83 | 0 | 425 |
| LightGBM, full set weighted | 0.992979 | 508 | 34 | 0 |
| XGBoost, full set | 0.992883 | 405 | 2 | 103 |
| XGBoost, full set weighted | 0.992288 | 508 | 33 | 0 |
| **LightGBM, full set with negative undersampling** | **1.000000** | **508** | **0** | **0** |

**Behaviour and networks.** With ordinary LightGBM, adding history improved AP by 0.001095. Adding the network fields produced no further observed change. The split contains few repeat senders and only five training rows have a defined seven-day amount z-score. This single comparison cannot establish a general benefit from history.

**Weighting and sampling.** Positive weighting recovered all 508 positives at the diagnostic cutoff for both boosters. This raised false alerts from one to 34 for LightGBM and from two to 33 for XGBoost. AP fell slightly for each. The highest AP belonged to the separate LightGBM fit with 5,113 positives and 600,584 sampled negatives. The fixed selection rule retained that estimator. The result of one seeded sample does not establish that undersampling generally wins.

**Temporal versus shuffled validation.** The unweighted full LightGBM control held out 48 randomly chosen hours from the first 504. Its AP was 0.868867 on 635,065 payments with 0.07259% positives, compared with 0.993255 on the chronological selection period. The samples have different prevalence and difficulty. The shuffled fit can also learn from hours later than those it evaluates. This comparison cannot isolate a causal effect of shuffling and was excluded from selection.

## Did calibration help?

The fitted probability was `sigmoid(0.999452 × raw margin − 3.240331)`. The positive slope preserved ranking. Both probability metrics deteriorated on the threshold and test periods.

| Period | Raw Brier | Calibrated Brier | Raw log loss | Calibrated log loss |
| --- | ---: | ---: | ---: | ---: |
| Threshold | 0.000000103 | 0.000007192 | 0.000010097 | 0.000031293 |
| Test | 0.000010566 | 0.000037877 | 0.000114333 | 0.000237380 |

With hypothetical costs of £10 per false alert and £500 per missed fraud, the empirical minimum on steps 553–600 was £0. The algorithm chose **0.3322339043399179**, the highest observed cut point achieving that minimum. The fixed cost-ratio cutoff of 10/510 also achieved £0 after calibration in that window.

| Predefined test comparison | False alerts | Misses | Hypothetical cost |
| --- | ---: | ---: | ---: |
| No alerts | 0 | 1,600 | £800,000 |
| Raw score at 10/510 | 2 | 1 | £520 |
| Calibrated probability at 10/510 | 0 | 1 | £500 |
| Frozen validation policy | 0 | 2 | £1,000 |

At a common cutoff, calibration removed two false alerts. The validation-selected threshold missed one additional case in the test period. We retained the frozen policy to preserve the original evaluation. A fresh period would be needed to assess a revised decision rule.

## How stable were the held-out results?

| Metric | Held-out value | 95% block bootstrap interval |
| --- | ---: | ---: |
| Average precision | 0.999820 | 0.999423–1.000000 |
| Precision | 100% | 100%–100% |
| Recall | 99.875% | 99.669%–100% |
| Cost per payment | £0.00966 | £0–£0.03502 |

The 300 replicates resampled 24 non-overlapping blocks of six hours, with a final five-hour block. All contained both classes. The intervals describe sampling variation conditional on the fitted model and policy. The test set had no false positives, so resampling it cannot produce one. The resulting narrow precision interval cannot establish a zero real-world false-positive rate. Longer dependencies, alternative training samples and changes in the simulator are outside these intervals.

F1 was 0.999375, ROC AUC was 0.999996 and the false-positive rate was 0%. At a review budget of 100 payments, precision was 100% and recall was 6.25%. Reviewing only the highest scores would leave most positives unexamined.

| Steps | Positives / payments | Misses | AP |
| --- | ---: | ---: | ---: |
| 601–624 | 272 / 13,885 | 0 | 1.000000 |
| 625–648 | 280 / 8,578 | 1 | 0.999353 |
| 649–672 | 248 / 14,661 | 1 | 1.000000 |
| 673–696 | 260 / 54,890 | 0 | 1.000000 |
| 697–720 | 268 / 11,287 | 0 | 1.000000 |
| 721–743 | 272 / 272 | 0 | Single class |

There is no monotonic deterioration across days. The two misses were a step-646 transfer smaller than its opening balance and a zero-value cash-out in step 671. The latter explains how perfect daily ranking can coexist with a missed fraud at a fixed threshold. In all three highest-scored examples the largest absolute TreeSHAP contribution came from the amount-to-balance ratio. A value of one contributed about +16 raw margin units. This is evidence about the simulator and fitted tree splits, with no causal interpretation.

## Verification and limits

Two full local runs on Python 3.12.13 with six threads produced identical native model bytes, policy, explanations and all 103,573 predictions. The reports matched apart from timing. Reloading the saved model reproduced the validation scores. DuckDB independently recovered the confusion matrix and AP from the saved scores and CSV labels. Opening balances and the derived ratio were checked against all 6,362,620 source payments. See the [aggregate JSON](benchmarks/wp4-local.json) for the exact parameters, versions, fingerprints and reliability tables.

The second run took a median **0.053 ms** and p95 **0.083 ms** to score one encoded row after warmup across 100 calls. This measures the model and sigmoid only. It excludes database access, feature computation, explanation, network and persistence costs.

The local checks passed Ruff, strict mypy and 78 unit tests, including both native booster formats. The Compose configuration validated. The [subsequent WP5 Compose run](wp5-validation.md) verified the container build and passed all 19 PostgreSQL integration tests, including the original 15. No production service or model promotion is part of this run.
