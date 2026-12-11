"""Short-lived connections for command-line jobs."""

import psycopg

from fraud_platform.config import database_url

type Connection = psycopg.Connection[tuple[object, ...]]


def connect() -> Connection:
    url = database_url()
    return psycopg.connect(
        **url.translate_connect_args(username="user", database="dbname"),
        connect_timeout=str(url.query["connect_timeout"]),
    )
