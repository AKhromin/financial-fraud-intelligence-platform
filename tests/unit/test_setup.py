import stat
import subprocess
import sys
from pathlib import Path


def test_env_is_private_and_setup_is_repeatable(tmp_path: Path) -> None:
    command = [sys.executable, str(Path("scripts/create_env.py").resolve())]
    subprocess.run(command, cwd=tmp_path, check=True)
    env = tmp_path / ".env"
    first = env.read_text()
    fields = dict(line.split("=", 1) for line in first.splitlines())
    assert set(fields) == {
        "FFIP_DB_PASSWORD",
        "POSTGRES_PASSWORD",
        "FFIP_API_PASSWORD",
        "FFIP_MLFLOW_PASSWORD",
        "FFIP_REPORT_PASSWORD",
    }
    assert len(set(fields.values())) == 5
    assert all(len(value) == 64 for value in fields.values())
    assert stat.S_IMODE(env.stat().st_mode) == 0o600

    subprocess.run(command, cwd=tmp_path, check=True)
    assert env.read_text() == first
    existing = "POSTGRES_PASSWORD=admin\nFFIP_DB_PASSWORD=owner"
    env.write_text(existing)
    subprocess.run(command, cwd=tmp_path, check=True)
    assert env.read_text().startswith(existing + "\nFFIP_API_PASSWORD=")
    wp5 = existing + "\nFFIP_API_PASSWORD=unchanged\n"
    env.write_text(wp5)
    subprocess.run(command, cwd=tmp_path, check=True)
    assert env.read_text().startswith(wp5 + "FFIP_MLFLOW_PASSWORD=")


def test_installed_package_imports_without_source_path(tmp_path: Path) -> None:
    # pytest also puts src on sys.path. A clean interpreter checks the installation itself.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import fraud_platform.demo, fraud_platform.ingestion.loader, "
            "fraud_platform.analytics.__main__, fraud_platform.ml.__main__, "
            "fraud_platform.api.main, fraud_platform.replay.__main__, "
            "fraud_platform.lifecycle.__main__, fraud_platform.monitoring.report",
        ],
        cwd=tmp_path,
        check=True,
    )
