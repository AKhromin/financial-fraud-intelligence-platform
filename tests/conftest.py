"""Invented PaySim-shaped examples. The third payment is deliberately invalid."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fraud_platform.api.scoring import Model
from fraud_platform.ml.features import ALL, Batch
from fraud_platform.ml.models import Calibration, Candidate, fit_tree
from fraud_platform.ml.scoring import Policy


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    return write_sample(tmp_path)


def write_sample(tmp_path: Path) -> Path:
    path = tmp_path / "tiny.csv"
    path.write_bytes(
        b"step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
        b"oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        b"1,PAYMENT,2.50,C1,60,57.50,M9,0,0,0,0\n"
        b"1,TRANSFER,40,C1,57.50,17.50,C2,0,40,1,1\n"
        b"2,DEBIT,-7,C4,9,2,C5,0,7,0,0\n"
        b"3,CASH_OUT,1.25,C2,40,38.75,C1,17.50,18.75,0,0\n"
        b"3,PAYMENT,2.50,C1,60,57.50,M9,0,0,0,0\n"
    )
    return path


@pytest.fixture
def model(tmp_path: Path) -> Model:
    return build_model(tmp_path)


def build_model(tmp_path: Path) -> Model:
    """Small, real booster with a zero cutoff to exercise the alert path."""
    rng = np.random.default_rng(42)
    x = rng.random((200, len(ALL)), dtype=np.float32)
    y = (x[:, ALL.index("amount")] > 0.5).astype(np.int8)
    train = Batch(x, y, np.ones(200, dtype=np.int64), np.arange(200))
    tree, _ = fit_tree(train, Candidate("lightgbm"), threads=1, rounds=4)
    version = Policy(tree, Calibration(0.7, -0.2), 0.0).save(tmp_path)
    return Model.load(tmp_path, version)


@pytest.fixture
def payment() -> dict[str, Any]:
    return dict(
        external_transaction_id="test-1",
        step=3,
        transaction_type="TRANSFER",
        origin_account_id="C1",
        destination_account_id="C2",
        amount="25.00",
        origin_balance_before="100.00",
    )
