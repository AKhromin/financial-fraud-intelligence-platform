"""Fetch the public Kaggle archive or prepare a local PaySim CSV/ZIP."""

import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

from fraud_platform.ingestion.validation import check_header, checksum

DATASET = "https://www.kaggle.com/datasets/ealaxi/paysim1"
DOWNLOAD = "https://www.kaggle.com/api/v1/datasets/download/ealaxi/paysim1"
MEMBER = "PS_20174392719_1491204439457_log.csv"
DEFAULT_CSV = Path("data/raw") / MEMBER


def provenance(csv: Path) -> tuple[str, str | None]:
    manifest = csv.with_suffix(".json")
    if not manifest.exists():
        return csv.name, None
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("invalid PaySim manifest")
    source, digest = metadata.get("source"), metadata.get("sha256")
    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(digest, str)
        or not re.fullmatch("[a-f0-9]{64}", digest)
    ):
        raise ValueError("invalid PaySim manifest")
    return source, digest


def prepare(csv: Path, local: Path | None = None) -> dict[str, str]:
    """Never replace an existing source snapshot. Hash the decompressed bytes."""
    csv.parent.mkdir(parents=True, exist_ok=True)
    manifest = csv.with_suffix(".json")
    if csv.exists():
        if local is not None and csv.resolve() != local.resolve():
            raise FileExistsError(f"Refusing to overwrite {csv}")
        source, expected = provenance(csv)
        with csv.open("rb") as stream:
            check_header(stream.readline())
            if not stream.readline():
                raise ValueError("CSV has no data rows")
        digest = checksum(csv)
        if expected and digest != expected:
            raise ValueError("PaySim CSV no longer matches its manifest")
    else:
        if manifest.exists():
            raise FileExistsError(f"Found {manifest} without its CSV. Check the original files.")
        with TemporaryDirectory(dir=csv.parent) as temp:
            archive = local
            source = DATASET if local is None else local.name
            if archive is None:
                archive = Path(temp) / "paysim.zip"
                with urlopen(DOWNLOAD, timeout=120) as response, archive.open("wb") as out:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
            candidate = Path(temp) / "paysim.csv"
            if archive.suffix.lower() == ".csv":
                shutil.copyfile(archive, candidate)
            else:
                try:
                    with ZipFile(archive) as zipped:
                        info = zipped.getinfo(MEMBER)
                        if info.file_size > 1_000_000_000:
                            raise ValueError("unexpectedly large PaySim archive member")
                        with zipped.open(info) as member, candidate.open("wb") as out:
                            shutil.copyfileobj(member, out, length=1024 * 1024)
                except (KeyError, BadZipFile) as exc:
                    raise ValueError("Expected the original Kaggle PaySim ZIP or CSV") from exc
            with candidate.open("rb") as stream:
                check_header(stream.readline())
                if not stream.readline():
                    raise ValueError("CSV has no data rows")
            digest = checksum(candidate)
            csv.hardlink_to(candidate)

    details = {"source": source, "sha256": digest}
    if not manifest.exists():
        with manifest.open("x", encoding="utf-8") as out:
            json.dump(details, out, indent=2)
            out.write("\n")
    return details
