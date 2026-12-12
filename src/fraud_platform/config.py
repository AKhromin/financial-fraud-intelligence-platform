"""Explicit connection settings for FFIP maintenance commands."""

import os

from sqlalchemy import URL


def database_url(*, api: bool = False) -> URL:
    """Build a driver URL without interpolating passwords into a connection string."""
    variable = "FFIP_API_PASSWORD" if api else "FFIP_DB_PASSWORD"
    password = os.getenv(variable)
    if not password or not password.strip():
        raise ValueError(f"{variable} is required. Run make env for local Compose.")

    try:
        port = int(os.getenv("FFIP_DB_PORT", "5432"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("FFIP_DB_PORT must be an integer between 1 and 65535") from None

    return URL.create(
        drivername="postgresql+psycopg",
        username="ffip_api" if api else "ffip_owner",
        password=password,
        host=os.getenv("FFIP_DB_HOST", "postgres"),
        port=port,
        database="ffip",
        query={"connect_timeout": "5"},
    )
