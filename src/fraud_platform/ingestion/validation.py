"""One PaySim event per physical CSV line. Preserve its original ordinal on rejection."""

import csv
import hashlib
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path
from typing import NamedTuple

HEADER = (
    "step",
    "type",
    "amount",
    "nameOrig",
    "oldbalanceOrg",
    "newbalanceOrig",
    "nameDest",
    "oldbalanceDest",
    "newbalanceDest",
    "isFraud",
    "isFlaggedFraud",
)
TYPES = frozenset({"CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"})
ACCOUNT = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
MONEY = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
CENT = Decimal("0.01")
MAX_EXCLUSIVE = Decimal("1e18")


class Payment(NamedTuple):
    step: int
    kind: str
    amount: Decimal
    origin: str
    origin_before: Decimal
    origin_after: Decimal
    destination: str
    destination_before: Decimal
    destination_after: Decimal
    fraud: bool
    flagged: bool


class Rejection(NamedTuple):
    raw: bytes
    reason: str


def money(raw: str, column: str) -> Decimal:
    """Accept exact cents, including Java scientific notation. Never round away a fraction."""
    if MONEY.fullmatch(raw):
        try:
            value = Decimal(raw)
            if value < MAX_EXCLUSIVE:
                cents = value.quantize(CENT)
                if value == cents:
                    return cents
        except InvalidOperation:
            pass
    raise ValueError(f"invalid {column}")


def parse(raw: bytes) -> Payment:
    try:
        values = next(csv.reader([raw.decode("utf-8")], strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("invalid CSV or UTF-8") from exc
    if len(values) != len(HEADER):
        raise ValueError("wrong field count")
    step, kind, amount, origin, ob, oa, dest, db, da, fraud, flag = (v.strip() for v in values)
    if not re.fullmatch(r"[0-9]{1,10}", step) or int(step) > 2_147_483_647:
        raise ValueError("invalid step")
    kind = kind.upper().replace("-", "_")
    if kind not in TYPES:
        raise ValueError("invalid type")
    for column, account in (("nameOrig", origin), ("nameDest", dest)):
        if not ACCOUNT.fullmatch(account):
            raise ValueError(f"invalid {column}")
    if fraud not in ("0", "1") or flag not in ("0", "1"):
        raise ValueError("invalid fraud indicator")
    return Payment(
        int(step),
        kind,
        money(amount, "amount"),
        origin,
        money(ob, "oldbalanceOrg"),
        money(oa, "newbalanceOrig"),
        dest,
        money(db, "oldbalanceDest"),
        money(da, "newbalanceDest"),
        fraud == "1",
        flag == "1",
    )


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_header(raw: bytes) -> None:
    try:
        columns = next(csv.reader([raw.decode("utf-8-sig")], strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("unreadable PaySim CSV header") from exc
    if tuple(columns) != HEADER:
        raise ValueError("expected the 11 PaySim columns in their original order")


def records(path: Path, limit: int | None = None) -> Iterator[tuple[int, Payment | Rejection]]:
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")
    with path.open("rb") as stream:
        check_header(stream.readline())
        for number, raw in enumerate(islice(stream, limit), start=1):
            try:
                entry = parse(raw)
            except ValueError as exc:
                yield number, Rejection(raw, str(exc))
            else:
                yield number, entry


@dataclass
class Quality:
    source_rows: int = 0
    rejected_rows: int = 0
    fraud_rows: int = 0
    flagged_rows: int = 0
    total_amount: Decimal = Decimal("0.00")
    first_step: int | None = None
    last_step: int | None = None
    types: dict[str, int] = field(default_factory=dict)
    rejection_reasons: dict[str, int] = field(default_factory=dict)

    @property
    def accepted_rows(self) -> int:
        return self.source_rows - self.rejected_rows

    def observe(self, entry: Payment | Rejection) -> None:
        self.source_rows += 1
        if isinstance(entry, Rejection):
            self.rejected_rows += 1
            reasons = self.rejection_reasons
            reasons[entry.reason] = reasons.get(entry.reason, 0) + 1
            return
        self.types[entry.kind] = self.types.get(entry.kind, 0) + 1
        self.total_amount += entry.amount
        self.fraud_rows += entry.fraud
        self.flagged_rows += entry.flagged
        if self.first_step is None:
            self.first_step = entry.step
        if self.last_step is not None and entry.step < self.last_step:
            raise ValueError(f"steps out of order at source row {self.source_rows}")
        self.last_step = entry.step

    def verify(self, *, full: bool = False) -> None:
        if not self.source_rows:
            raise ValueError("no data rows in PaySim CSV")
        if full and (
            self.accepted_rows != 6_362_620
            or self.rejected_rows
            or self.fraud_rows != 8_213
            or self.flagged_rows != 16
            or (self.first_step, self.last_step) != (1, 743)
            or self.total_amount != Decimal("1144392944759.77")
        ):
            raise ValueError(
                "full PaySim check failed. Compare these totals with docs/wp2-validation.md. "
                f"{self.report()}"
            )

    def report(self) -> dict[str, object]:
        # Keep the exact cents in JSON, including trailing zeros.
        return {
            **asdict(self),
            "accepted_rows": self.accepted_rows,
            "total_amount": str(self.total_amount),
        }
