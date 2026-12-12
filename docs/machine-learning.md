# WP4 · Offline fraud modelling

The experiment compares models on completed-hour features, calibrates one candidate, chooses an alert threshold and evaluates the frozen policy on later payments. See the [executed notebook](../notebooks/wp4-eda.ipynb), [research results](wp4-validation.md) and [model card](model-card.md).

## Reproduce the run

Keep the unmodified PaySim CSV and full WP3 export. On a fresh checkout follow the [import and feature instructions](../README.md#import-paysim) through `make wp3`. On macOS the native boosters need OpenMP. Install it once with `brew install libomp` if it is missing.

```sh
make wp4-profile
make wp4
```

The first command is optional. It verifies inputs, prints the split counts and writes `artifacts/wp4/profile.json`. The notebook reads this file or the most recent completed training profile. Its saved cells and figure can be viewed on GitHub. To rerun them, use a Jupyter kernel with Matplotlib.

`make wp4` runs the locked installation, lint, formatting, strict types, unit tests and full experiment on the host. It needs several GiB of working memory for the six-million-row design matrix and the logistic solver. It never connects to PostgreSQL. `make train` runs just the experiment. To use another verified copy of the same export, set `FOLDER` to the directory containing its manifest.

For the optional isolated container, build the worker first and run the training service as the caller so that the output is readable. Its network is disabled, the inputs are read-only and the container receives no database password.

```sh
make build
mkdir -p artifacts/wp4
docker compose run --rm --user "$(id -u):$(id -g)" training
```

The default settings are equivalent to the following command.

```sh
make train ML_ARGS="--threads 6 --k 100 --repeats 300 --fp-cost 10 --fn-cost 500"
```

Costs are hypothetical. Specify the assumptions before looking at test results. Once you have used the holdout to change a policy, measuring the change requires a new untouched period.

## How time and labels are handled

[Input validation](../src/fraud_platform/ml/data.py) checks the original source checksum, the v1 manifest and Parquet fingerprint, schema, counts and 743 hourly groups. A single-threaded DuckDB scan numbers the original CSV rows in file order. It verifies each row against the ordered export, including the amount, type, time, pre-payment balances, merchant handling and balance ratio. Labels come from the matching CSV's `isFraud` field and stay in a separate temporary table. This lets the experiment use the same immutable inputs without a live database.

The [WP3 history windows](analytics.md) exclude all payments from the current hour. An earlier validation payment can contribute to a later payment's history as it would during replay. Its fraud label cannot contribute. The [design matrix](../src/fraud_platform/ml/features.py) uses an explicit allowlist with no row numbers, steps, account identifiers, post-payment balances, simulator flags or outcomes. Two categorical inputs become five transaction indicators and one merchant indicator. The other 28 numeric or Boolean fields give **34 encoded columns**. Trees retain missing values. Logistic regression uses signed log transforms for numeric scale, zero fill and nine indicators to distinguish missing history from observed zero.

| Inclusive steps | Purpose | What can change |
| --- | --- | --- |
| 1–456 | Training | Estimator parameters, class weights and training sample |
| 457–504 | Selection | Choice among eight fixed boosting experiments |
| 505–552 | Calibration | Slope and intercept of a sigmoid on the chosen model's raw margin |
| 553–600 | Threshold | One decision cutoff at the specified error costs |
| 601–743 | Test | Nothing. The saved policy is reloaded before this matrix is read. |

The preliminary prevalence study uses aggregate label counts to ensure every partition contains both classes. The [experiment](../src/fraud_platform/ml/experiment.py) loads each modelling period in order. Its selection function receives training and selection batches alone. No estimator is refit after selection.

## What the comparisons measure

- **Baselines.** The majority classifier issues no alerts. The rule assigns 0.5 to transfers and cash-outs, plus 0.25 for an amount at least 200,000 units and 0.25 for an amount-to-balance ratio of one. Other types score zero. The cutoff is 0.75. This score orders evidence and has no probability interpretation. Logistic regression runs with ordinary and balanced weights.
- **Boosting.** [LightGBM and XGBoost](../src/fraud_platform/ml/models.py) each run on all training rows with unit weights, then with positive weight equal to the training negative-to-positive count ratio. A separate LightGBM fit keeps every positive and independently retains negatives with probability 0.1. All validation and test rows remain intact. The seed is 42, with 120 rounds, depth at most six and learning rate 0.1. The other parameters are recorded per fit.
- **Ablations.** Hold unweighted LightGBM fixed. Start with the current payment and balances, add origin and recipient behaviour, then add counterparty and network fields. A fourth fit removes both opening balances and their derived ratio from the full model.
- **Time diagnostic.** After selection, a separate unweighted LightGBM fit randomly holds out 48 whole hours from steps 1–504. Its training hours can occur after its evaluation hours. This is a deliberately retrospective comparison. The model is discarded and cannot affect calibration or the policy.

[Average precision](../src/fraud_platform/ml/metrics.py) uses scikit-learn's sum of precision weighted by recall increments. This differs from trapezoidal area under a precision–recall curve. The highest selection AP among the eight boosters wins, with the first declared candidate winning an exact tie. The selection table uses a 0.5 cutoff for learned scores solely to compare the effect of weighting. A decision threshold comes later.

## Calibration and cost

A logistic regression on raw margins fits two numbers, slope and intercept. The resulting probability is `sigmoid(slope × margin + intercept)`. A positive slope preserves rank. Calibration can still affect the number of alerts for a fixed probability cutoff. Compare Brier score and log loss before and after calibration. Lower values are better. The reliability tables report mean predictions and observed rates in non-empty bins with boundaries at 0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5 and 0.9.

The default validation objective is **£10 × false positives + £500 × false negatives**. The optimiser sorts the scores once and tests each distinct cutoff using `probability >= cutoff`. It includes sending no alerts and favours fewer alerts for tied costs. A null cutoff represents no alerts. For comparison, equal expected decision costs under perfect calibration imply a fixed cutoff of `10 / (10 + 500)`. Both policies are specified before evaluation.

Precision and recall at K use the expected number of positives under uniform tie-breaking at the last available slot. A day without both classes gets null AP and ROC AUC. Precision is defined as zero if no alerts fire. Uncertainty comes from resampling six-hour blocks of the test set with replacement, keeping every payment in a drawn block together and the policy fixed.

## Inspect a completed run

Each successful run publishes a new timestamped directory in `artifacts/wp4/`. A failed run leaves earlier results intact. Only load trusted local models. The digest and version detect accidental mismatches and do not authenticate the producer.

| File | Contents |
| --- | --- |
| `profile.json` | Snapshot provenance, hourly counts and chronological boundaries |
| `report.json` | Environment, settings, comparisons, calibration, costs, daily test metrics and intervals |
| `model.txt` or `model.ubj` | Native LightGBM or XGBoost estimator |
| `policy.json` | Ordered input names, model digest, calibration, threshold and version |
| `predictions.parquet` | Every test row's key, step, probability, risk score of 100 times probability, alert decision and version |
| `explanations.json` | Three highest scores and up to three additional examples closest to the cutoff |
| `model-card.md` | Intended use, limitations and measured performance |

[Native TreeSHAP](../src/fraud_platform/ml/scoring.py) returns each encoded feature's value and signed contribution. Adding the contributions to the base value reconstructs the raw margin. Applying the saved calibration then gives the probability. A contribution of two means two raw model units. It does not mean a two-percentage-point change or show causation.

The pipeline re-scores the threshold period after reloading the model. It also reads the saved predictions back into DuckDB, joins them to the isolated CSV labels and independently recomputes the confusion matrix and average precision. No model is promoted, and no live alert is created.
