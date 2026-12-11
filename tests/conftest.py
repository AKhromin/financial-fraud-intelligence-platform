"""Invented PaySim-shaped examples. The third payment is deliberately invalid."""

from pathlib import Path

import pytest


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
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
