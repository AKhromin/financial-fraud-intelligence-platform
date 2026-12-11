"""Exercise PostgreSQL COPY and a time cutoff without persisting financial records."""

from decimal import Decimal

import psycopg

from fraud_platform.config import database_url

# Deliberately tiny, invented payments in simulated units. These are not PaySim rows.
SAMPLE = (
    (1, "PAYMENT", Decimal("12.50")),
    (2, "TRANSFER", Decimal("40.00")),
    (3, "CASH_OUT", Decimal("90.00")),
    (3, "PAYMENT", Decimal("7.50")),
    (4, "TRANSFER", Decimal("100.00")),
)


def connect() -> psycopg.Connection[tuple[object, ...]]:
    url = database_url()
    return psycopg.connect(
        **url.translate_connect_args(username="user", database="dbname"),
        connect_timeout=str(url.query["connect_timeout"]),
    )


def load_sample(connection: psycopg.Connection[tuple[object, ...]]) -> None:
    """Keep each run private to the connection's current transaction."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TEMP TABLE sample_transactions (
                step integer NOT NULL CHECK (step >= 0),
                transaction_type text NOT NULL,
                amount numeric(20, 2) NOT NULL CHECK (amount >= 0)
            ) ON COMMIT DROP
            """
        )
        with cursor.copy(
            "COPY sample_transactions (step, transaction_type, amount) FROM STDIN"
        ) as stream:
            for payment in SAMPLE:
                stream.write_row(payment)


def history_before(
    connection: psycopg.Connection[tuple[object, ...]], step: int
) -> tuple[int, Decimal]:
    """Exclude the entire current step because within-hour ordering is unknown."""
    row = connection.execute(
        """
        SELECT count(*), coalesce(sum(amount), 0.00)
        FROM pg_temp.sample_transactions
        WHERE step < %s
        """,
        (step,),
    ).fetchone()
    if row is None or not isinstance(row[0], int) or not isinstance(row[1], Decimal):
        raise RuntimeError("Unexpected PostgreSQL aggregate result")
    return row[0], row[1]


def main() -> None:
    with connect() as connection:
        load_sample(connection)
        count, total = history_before(connection, 3)
        if (count, total) != (2, Decimal("52.50")):
            raise RuntimeError("The sample history does not match the expected result")
    print(
        f"Loaded {len(SAMPLE)} temporary rows. "
        f"Before step 3: {count} transactions, {total:.2f} units."
    )
    print("Committed successfully. The temporary table has been dropped.")


if __name__ == "__main__":
    main()
