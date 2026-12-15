"""Create local Compose credentials and preserve credentials on existing volumes."""

import os
import secrets
from pathlib import Path

PASSWORDS = (
    "POSTGRES_PASSWORD",
    "FFIP_DB_PASSWORD",
    "FFIP_API_PASSWORD",
    "FFIP_MLFLOW_PASSWORD",
    "FFIP_REPORT_PASSWORD",
)


def create_env(path: Path) -> None:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        # Never rotate existing passwords or invent missing credentials for an old volume.
        contents = path.read_text(encoding="utf-8")
        keys = {line.partition("=")[0].strip() for line in contents.splitlines()}
        missing = [key for key in PASSWORDS[2:] if key not in keys]
        if missing:
            with path.open("a", encoding="utf-8") as env:
                if contents and not contents.endswith("\n"):
                    env.write("\n")
                for key in missing:
                    env.write(f"{key}={secrets.token_hex(32)}\n")
        return

    with os.fdopen(fd, "w", encoding="utf-8") as env:
        for key in PASSWORDS:
            env.write(f"{key}={secrets.token_hex(32)}\n")


if __name__ == "__main__":
    create_env(Path(".env"))
