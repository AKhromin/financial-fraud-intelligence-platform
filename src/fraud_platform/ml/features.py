"""Fixed pre-payment design matrix. No target-dependent feature transformations."""

from dataclasses import dataclass

import duckdb
import numpy as np
from numpy.typing import NDArray

from fraud_platform.analytics.snapshot import FEATURES
from fraud_platform.ingestion.validation import TYPES
from fraud_platform.ml.data import PERIODS

Matrix = NDArray[np.float32]
Labels = NDArray[np.int8]
Scores = NDArray[np.float64]
Integers = NDArray[np.int64]

# Use the simulator's known categories, never a vocabulary learned from future hours.
CATEGORIES = {
    **{f"type_{kind}": f"transaction_type = '{kind}'" for kind in sorted(TYPES)},
    "merchant": "destination_account_type = 'MERCHANT'",
}
PAYMENT = (*CATEGORIES, "amount", "log_amount")
BALANCES = ("origin_balance_before", "destination_balance_before", "amount_to_balance_ratio")
NETWORK = (
    "unique_recipients_7d",
    "prior_counterparty_count",
    "is_new_recipient",
    "in_degree",
    "out_degree",
    "weighted_in_degree",
    "weighted_out_degree",
    "reciprocal_connections",
)
BEHAVIOUR = (
    "outgoing_count_1h",
    "outgoing_count_24h",
    "outgoing_count_7d",
    "outgoing_amount_24h",
    "incoming_amount_24h",
    "mean_transaction_amount_7d",
    "std_transaction_amount_7d",
    "amount_z_score",
    "cash_out_ratio",
    "transfer_ratio",
    "account_age_hours",
    "hours_since_last_transaction",
    "recipient_incoming_count_1h",
    "recipient_incoming_count_24h",
    "recipient_incoming_amount_24h",
)
ALL = PAYMENT + BALANCES + BEHAVIOUR + NETWORK
GROUPS = {
    "transaction": PAYMENT + BALANCES,
    "behaviour": PAYMENT + BALANCES + BEHAVIOUR,
    "full": ALL,
    "no_balances": PAYMENT + BEHAVIOUR + NETWORK,
}


@dataclass(frozen=True)
class Batch:
    x: Matrix
    y: Labels
    steps: Integers
    ids: Integers

    def select(self, group: str) -> Matrix:
        columns = GROUPS[group]
        if columns == ALL[: len(columns)]:
            return self.x[:, : len(columns)]
        return self.x[:, [ALL.index(name) for name in columns]]


def read_period(db: duckdb.DuckDBPyConnection, period: str) -> Batch:
    """Read just one verified window, preserving the source ordering of both scans."""
    start, end = PERIODS[period]
    if set(ALL) - set(CATEGORIES) != set(FEATURES) - {
        "transaction_type",
        "destination_account_type",
    }:
        raise ValueError("Update the explicit feature groups for the new schema")
    projection = ", ".join(f"({CATEGORIES.get(k, k)})::FLOAT AS {k}" for k in ALL)
    # All SQL identifiers are fixed by the v1 contract above. The two tables were
    # reconciled row by row in prepare(). Check keys again before dropping them.
    features = db.execute(
        f"SELECT source_row_id, step, {projection} FROM features WHERE step BETWEEN ? AND ?",
        [start, end],
    ).fetchnumpy()
    targets = db.execute(
        "SELECT ordinal, target FROM targets WHERE hour_id BETWEEN ? AND ?", [start, end]
    ).fetchnumpy()
    if not np.array_equal(features["source_row_id"], targets["ordinal"]):
        raise ValueError("Misaligned targets")
    y = np.asarray(targets["target"], dtype=np.int8)
    if not 0 < y.sum() < y.size:
        raise ValueError(f"Both classes required for {period}")
    x = np.empty((len(y), len(ALL)), dtype=np.float32, order="F")
    for column, name in enumerate(ALL):
        values = np.ma.filled(features.pop(name), np.nan)
        if np.isinf(values).any():
            raise ValueError(f"Infinite value in {name}")
        x[:, column] = values
    return Batch(x, y, features["step"].astype(np.int64), features["source_row_id"])


def rules(x: Matrix) -> Scores:
    """Two votes for a transfer or withdrawal, one for each additional signal."""
    eligible = (x[:, ALL.index("type_CASH_OUT")] + x[:, ALL.index("type_TRANSFER")]) > 0
    large = x[:, ALL.index("amount")] >= 200_000
    drain = x[:, ALL.index("amount_to_balance_ratio")] == 1
    return np.asarray(eligible * (2.0 + large + drain) / 4, dtype=np.float64)


def logistic_inputs(x: Matrix) -> Matrix:
    """Compress large values and distinguish undefined history from real zero."""
    # Fixed scaling avoids amplifying extremely rare columns (e.g. five z-scores).
    nullable = (
        "destination_balance_before",
        "amount_to_balance_ratio",
        "mean_transaction_amount_7d",
        "std_transaction_amount_7d",
        "amount_z_score",
        "cash_out_ratio",
        "transfer_ratio",
        "account_age_hours",
        "hours_since_last_transaction",
    )
    out = np.empty((len(x), len(ALL) + len(nullable)), dtype=np.float32, order="F")
    for j, name in enumerate(ALL):
        raw = x[:, j]
        values = np.nan_to_num(raw, nan=0.0)
        if name in nullable:
            out[:, len(ALL) + nullable.index(name)] = np.isnan(raw)
        if name in CATEGORIES or name in ("is_new_recipient", "cash_out_ratio", "transfer_ratio"):
            out[:, j] = values
        else:
            out[:, j] = np.sign(values) * np.log1p(np.abs(values))
    return out
