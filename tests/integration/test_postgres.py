"""Run against the migrated Compose database with FFIP_INTEGRATION=1."""

import os
from collections.abc import Iterator
from decimal import Decimal

import psycopg
import pytest

from fraud_platform.database import connect
from fraud_platform.demo import history_before, load_sample

pytestmark = pytest.mark.integration


@pytest.fixture
def db() -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    if os.getenv("FFIP_INTEGRATION") != "1":
        pytest.skip("Use make verify to run the PostgreSQL integration suite")
    with connect() as connection:
        yield connection


def test_database_role_and_schemas(db: psycopg.Connection[tuple[object, ...]]) -> None:
    role = db.execute(
        """
        SELECT current_database(), current_user, rolsuper, rolcreatedb, rolcreaterole
        FROM pg_roles WHERE rolname = current_user
        """
    ).fetchone()
    assert role == ("ffip", "ffip_owner", False, False, False)
    owned = db.execute(
        "SELECT nspname FROM pg_namespace WHERE pg_get_userbyid(nspowner) = current_user"
    )
    assert {"staging", "core", "analytics", "ml", "fraud", "audit"} <= {row[0] for row in owned}
    assert db.execute("SELECT version_num FROM public.alembic_version").fetchone() is not None


def test_copy_and_temporal_cutoff(db: psycopg.Connection[tuple[object, ...]]) -> None:
    load_sample(db)
    assert history_before(db, 1) == (0, Decimal("0.00"))
    assert history_before(db, 3) == (2, Decimal("52.50"))
    assert history_before(db, 5) == (5, Decimal("250.00"))
    db.execute(
        """
        INSERT INTO pg_temp.sample_transactions VALUES
          (3, 'TRANSFER', 5000.00), (10, 'CASH_OUT', 6000.00)
        """
    )
    assert history_before(db, 3) == (2, Decimal("52.50"))


def test_constraints_and_cleanup(db: psycopg.Connection[tuple[object, ...]]) -> None:
    load_sample(db)
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        db.execute("INSERT INTO pg_temp.sample_transactions VALUES (4, 'PAYMENT', -1.00)")
    assert history_before(db, 5) == (5, Decimal("250.00"))
    db.commit()
    assert db.execute("SELECT to_regclass('pg_temp.sample_transactions')").fetchone() == (None,)
    load_sample(db)
    assert history_before(db, 5) == (5, Decimal("250.00"))
