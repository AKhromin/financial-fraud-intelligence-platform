"""Create local Compose credentials once, without displaying or replacing them."""

import os
import secrets
from pathlib import Path


def create_env(path: Path) -> None:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return

    with os.fdopen(fd, "w", encoding="utf-8") as env:
        for key in ("POSTGRES_PASSWORD", "FFIP_DB_PASSWORD"):
            env.write(f"{key}={secrets.token_hex(32)}\n")


if __name__ == "__main__":
    create_env(Path(".env"))
