"""Create local Compose credentials and preserve credentials on existing volumes."""

import os
import secrets
from pathlib import Path


def create_env(path: Path) -> None:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        # Upgrade a WP1–WP4 installation without rotating its database passwords.
        contents = path.read_text(encoding="utf-8")
        if not any(
            line.partition("=")[0].strip() == "FFIP_API_PASSWORD" for line in contents.splitlines()
        ):
            with path.open("a", encoding="utf-8") as env:
                if contents and not contents.endswith("\n"):
                    env.write("\n")
                env.write(f"FFIP_API_PASSWORD={secrets.token_hex(32)}\n")
        return

    with os.fdopen(fd, "w", encoding="utf-8") as env:
        for key in ("POSTGRES_PASSWORD", "FFIP_DB_PASSWORD", "FFIP_API_PASSWORD"):
            env.write(f"{key}={secrets.token_hex(32)}\n")


if __name__ == "__main__":
    create_env(Path(".env"))
