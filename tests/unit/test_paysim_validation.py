import json
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from fraud_platform.ingestion.__main__ import inspect_csv
from fraud_platform.ingestion.acquire import DEFAULT_CSV, MEMBER, prepare, provenance
from fraud_platform.ingestion.validation import (
    Payment,
    Quality,
    Rejection,
    checksum,
    money,
    parse,
    records,
)


def test_normalisation_and_scientific_notation() -> None:
    row = parse(b'3," cash-out ",1.23456789E7,C1,1,0,M2,0,0,0,1\r\n')
    assert row.kind == "CASH_OUT"
    assert row.amount == Decimal("12345678.90")
    assert not row.fraud and row.flagged
    assert money("999999999999999999.99", "amount") == Decimal("999999999999999999.99")


@pytest.mark.parametrize(
    "amount",
    [
        "NaN",
        "Infinity",
        "1_000",
        "-1",
        "0.001",
        "",
        "1e18",
        "1e-999",
        "1e9999999999999999999999",
    ],
)
def test_invalid_amounts(amount: str) -> None:
    with pytest.raises(ValueError, match="amount"):
        money(amount, "amount")


@pytest.mark.parametrize(
    ("position", "invalid"),
    [
        (0, b"-1"),
        (0, b"2147483648"),
        (1, b"CARD"),
        (3, b""),
        (3, b"C" * 65),
        (4, b"-500"),
        (5, b"NaN"),
        (6, b"\x00"),
        (7, b""),
        (8, b"1.234"),
        (9, b"2"),
        (10, b"no"),
        (1, b"\xff"),
    ],
)
def test_malformed_fields(position: int, invalid: bytes) -> None:
    row = b"1,CASH_IN,2,C1,3,5,C2,0,0,1,0".split(b",")
    row[position] = invalid
    with pytest.raises(ValueError):
        parse(b",".join(row))


def test_preserve_ordinals_and_raw_bytes(sample_csv: Path) -> None:
    with sample_csv.open("ab") as f:
        f.write(b'\n"unclosed\n1,broken\n\xff\n')
    rows = list(records(sample_csv))
    assert [n for n, row in rows if isinstance(row, Payment)] == [1, 2, 4, 5]
    assert [n for n, row in rows if isinstance(row, Rejection)] == [3, 6, 7, 8, 9]
    assert rows[-1][1] == Rejection(b"\xff\n", "invalid CSV or UTF-8")
    with pytest.raises(ValueError, match="positive"):
        list(records(sample_csv, limit=0))


def test_report_and_prefix_share_whole_file_digest(sample_csv: Path) -> None:
    head = inspect_csv(sample_csv, 2, False)
    all_rows = inspect_csv(sample_csv, None, False)
    assert head["sha256"] == all_rows["sha256"] == checksum(sample_csv)
    assert head["accepted_rows"] == 2 and head["last_step"] == 1
    assert head["total_amount"] == "42.50"
    assert all_rows["total_amount"] == "46.25"
    assert all_rows["types"] == {"PAYMENT": 2, "TRANSFER": 1, "CASH_OUT": 1}
    assert all_rows["rejection_reasons"] == {"invalid amount": 1}
    assert all_rows["fraud_rows"] == all_rows["flagged_rows"] == 1
    with pytest.raises(ValueError, match="full PaySim"):
        inspect_csv(sample_csv, None, True)


def test_empty_wrong_header_and_order(sample_csv: Path) -> None:
    original = sample_csv.read_bytes()
    for data in (b"", b"step,type\n", original.splitlines(keepends=True)[0]):
        sample_csv.write_bytes(data)
        with pytest.raises(ValueError):
            inspect_csv(sample_csv, None, False)
    sample_csv.write_bytes(original + original.splitlines()[1])
    with pytest.raises(ValueError, match="out of order"):
        inspect_csv(sample_csv, None, False)


def test_zip_import_is_repeatable_and_checks_manifest(sample_csv: Path, tmp_path: Path) -> None:
    zipped = tmp_path / "download.zip"
    with ZipFile(zipped, "w") as archive:
        archive.write(sample_csv, MEMBER)
        archive.writestr("../unrelated", b"ignored")
    destination = tmp_path / "data" / "paysim.csv"
    report = prepare(destination, zipped)
    assert report == prepare(destination)
    assert not (tmp_path / "unrelated").exists()
    assert provenance(destination) == (zipped.name, checksum(sample_csv))
    assert json.loads(destination.with_suffix(".json").read_text()) == report
    with pytest.raises(FileExistsError):
        prepare(destination, sample_csv)
    destination.write_bytes(destination.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="manifest"):
        prepare(destination)


def test_invalid_download_leaves_no_partial_csv(tmp_path: Path) -> None:
    archive = tmp_path / "missing.zip"
    archive.write_bytes(b"<html>Sign in</html>")
    output = tmp_path / "data" / "paysim.csv"
    with pytest.raises(ValueError, match="Kaggle"):
        prepare(output, archive)
    assert not output.exists() and not output.with_suffix(".json").exists()


def test_uploaded_csv_is_used_in_place(
    sample_csv: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert Path("data/raw") / MEMBER == DEFAULT_CSV
    DEFAULT_CSV.parent.mkdir(parents=True)
    sample_csv.rename(DEFAULT_CSV)
    before = DEFAULT_CSV.stat()
    report = prepare(DEFAULT_CSV)
    assert report["sha256"] == checksum(DEFAULT_CSV)
    assert report["source"] == MEMBER
    assert DEFAULT_CSV.stat().st_mtime_ns == before.st_mtime_ns
    assert list(DEFAULT_CSV.parent.glob("*.csv")) == [DEFAULT_CSV]


@pytest.mark.parametrize("invalid", [[], {}, {"source": "local", "sha256": "x" * 64}])
def test_reject_invalid_manifest(sample_csv: Path, invalid: object) -> None:
    sample_csv.with_suffix(".json").write_text(json.dumps(invalid))
    with pytest.raises(ValueError, match="manifest"):
        provenance(sample_csv)


def test_release_checks_detect_a_single_cent_change() -> None:
    quality = Quality(
        source_rows=6_362_620,
        first_step=1,
        last_step=743,
        fraud_rows=8213,
        flagged_rows=16,
        total_amount=Decimal("1144392944759.77"),
    )
    quality.verify(full=True)
    quality.total_amount += Decimal("0.01")
    with pytest.raises(ValueError, match="full PaySim"):
        quality.verify(full=True)
