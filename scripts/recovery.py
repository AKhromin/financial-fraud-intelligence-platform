"""Back up local FFIP and prove the dump restores in a fresh, isolated Compose project."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

COMPOSE = ["docker", "compose"]
PSQL = ["exec", "-T", "postgres", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-U", "postgres"]
# A view created WITH NO DATA cannot be scanned and is distinct from an empty view.
PROFILE = r"""
SELECT CASE WHEN ispopulated THEN
    format('SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename)
    ELSE format('SELECT %L, %L', schemaname || '.' || tablename, 'unpopulated')
END
FROM (
    SELECT schemaname, tablename, true AS ispopulated FROM pg_tables
    UNION ALL SELECT schemaname, matviewname, ispopulated FROM pg_matviews
) t WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1 \gexec
"""
EXTRA = """
SELECT 'head', version_num FROM public.alembic_version;
SELECT 'amount', sum(amount) FROM core.transactions;
SELECT 'audit', md5(string_agg(to_jsonb(h)::text, ',' ORDER BY case_id,revision))
FROM fraud.case_status_history h;
SELECT 'evidence', md5(string_agg(md5(snapshot::text), ',' ORDER BY evidence_id))
FROM fraud.case_evidence;
SELECT 'report_access', has_function_privilege(
    'ffip_report', 'fraud.report_input(bigint,bigint)', 'EXECUTE');
"""


def query(project: list[str], database: str, sql: str) -> str:
    return subprocess.run(
        [*project, *PSQL, "-d", database], check=True, input=sql, text=True, stdout=subprocess.PIPE
    ).stdout.strip()


def signature(project: list[str], database: str) -> dict[str, str]:
    sql = PROFILE + (EXTRA if database == "ffip" else "")
    return dict(line.split("|", 1) for line in query(project, database, sql).splitlines())


def backup(folder: Path, database: str) -> dict[str, Any]:
    before = signature(COMPOSE, database)
    dump = folder / f"{database}.dump"
    start = perf_counter()
    with dump.open("xb") as target:
        subprocess.run(
            [*COMPOSE, "exec", "-T", "postgres", "pg_dump", "-Fc", "-U", "postgres", database],
            stdout=target,
            check=True,
        )
    seconds = perf_counter() - start
    digest = hashlib.sha256()
    with dump.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return {
        "bytes": dump.stat().st_size,
        "sha256": digest.hexdigest(),
        "backup_seconds": round(seconds, 3),
        "profile": before,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="Keep the verified clone for a demo")
    args = parser.parse_args()
    os.umask(0o077)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")  # noqa: UP017
    folder = Path("artifacts/wp8/backups") / stamp
    folder.mkdir(parents=True)
    databases = ["ffip"]
    if query(COMPOSE, "ffip", "SELECT 1 FROM pg_database WHERE datname='ffip_mlflow'"):
        databases.append("ffip_mlflow")
    print(f"Saving {databases} under {folder}", flush=True)
    records = {name: backup(folder, name) for name in databases}
    (folder / "manifest.json").write_text(json.dumps(records, indent=2) + "\n")

    # Never accept an existing project name or direct the restore to the source service.
    name = "ffip-restore-" + secrets.token_hex(8)
    clone = [*COMPOSE, "-p", name]
    keep = False
    try:
        subprocess.run([*clone, "up", "--detach", "--wait", "postgres"], check=True)
        for script in ["api-role"] + (["mlflow"] if "ffip_mlflow" in databases else []):
            query(clone, "ffip", Path(f"docker/{script}.sql").read_text())
        for db, record in records.items():
            start = perf_counter()
            with (folder / f"{db}.dump").open("rb") as source:
                subprocess.run(
                    [
                        *clone,
                        "exec",
                        "-T",
                        "postgres",
                        "pg_restore",
                        "--exit-on-error",
                        "-U",
                        "postgres",
                        "-d",
                        db,
                    ],
                    stdin=source,
                    check=True,
                )
            record["restore_seconds"] = round(perf_counter() - start, 3)
            if signature(clone, db) != record["profile"]:
                raise RuntimeError("Restore mismatch. Pause writes before retrying the drill.")
            print(f"Verified {db} in {record['restore_seconds']} seconds", flush=True)
        (folder / "verified.json").write_text(json.dumps(records, indent=2) + "\n")
        keep = args.keep
        if keep:
            print(f"Verified demo clone {name}. Remove only this clone after use with")
            print(f"docker compose -p {name} --profile jobs --profile agent down --volumes")
    finally:
        if not keep:
            subprocess.run([*clone, "down", "--volumes"], check=True)


if __name__ == "__main__":
    main()
