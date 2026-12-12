# Model card · wp4-911786e1f4bda9dd

**Status** · Offline research candidate, 12 December 2026. No deployment approval.

**Intended use** · Study time-based fraud classification, cost-sensitive decisions and explanations on the synthetic PaySim release. Do not use these scores to block transactions, accuse an account holder or make decisions about real people.

## Data and model

The [WP3 feature snapshot](analytics.md) supplies 30 candidate inputs, encoded as 34 columns. All history ends before the current hour. Opening balances, payment type, amount, historical activity and directed network features are available. Identifiers, step, fraud labels, simulator flags and post-payment balances are excluded from the design matrix.

LightGBM 4.6.0 used 120 rounds, depth six, 31 leaves and a 0.1 learning rate. It trained on steps 1–456, retaining all 5,113 positives and 600,584 randomly sampled negatives with seed 42. Its selection-period average precision of 1.0 was the highest of eight boosting candidates. Steps 457–504 selected the estimator, 505–552 calibrated its margins and 553–600 fixed the threshold.

## Output and evidence

The local policy applies a fitted sigmoid to the raw margin and multiplies the probability by 100 for display. It issues a simulated alert at a probability of at least 0.3322339043399179. Costs of £10 per false alert and £500 per miss are hypothetical. Native TreeSHAP contributions reconstruct the raw margin. Their values describe the model's behaviour and cannot prove that an account committed fraud.

| Held-out steps 601–743 | Result |
| --- | ---: |
| Payments / positives | 103,573 / 1,600 |
| True positives / false positives / misses | 1,598 / 0 / 2 |
| Average precision / F1 | 0.999820 / 0.999375 |
| Precision / recall | 100% / 99.875% |
| Brier score before / after calibration | 0.000010566 / 0.000037877 |
| Hypothetical cost | £1,000 |

## Risks and limitations

- The model relies heavily on artificial balance patterns. An exact match between the amount and opening balance occurred in 1,550 of 1,600 test positives and no test negatives.
- PaySim provides hourly timing, few repeat senders and limited fraud mechanisms. The final 23 hours contain only positives. The data lack reliable identity, device, location and IP information. Connections cannot establish common ownership.
- Calibration worsened Brier score and log loss. The frozen threshold cost more on the test period than the predefined cost-ratio comparator. Revisit calibration and decision stability on new data before considering promotion.
- A later replay should track input missingness, balance ratios, score and alert volumes by step and payment type. Once labels arrive, compare prevalence, average precision, recall, calibration and cost with these reference results. Real-world effectiveness and fairness remain unassessed.

The model SHA-256 is `99f2d1d2d82298fe6cf621b19558364cc0e1c6f17f3b5eec0036931d7c8dc7f3`. The [run record](benchmarks/wp4-local.json) contains input fingerprints and parameters. The [research report](wp4-validation.md) covers uncertainty and comparisons. Follow the [training guide](machine-learning.md) to reproduce the candidate locally.
