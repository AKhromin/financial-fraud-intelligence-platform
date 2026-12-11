import pytest

from fraud_platform.config import database_url


@pytest.mark.parametrize("password", [None, "", "   "])
def test_missing_password_fails_closed(
    monkeypatch: pytest.MonkeyPatch, password: str | None
) -> None:
    if password is None:
        monkeypatch.delenv("FFIP_DB_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("FFIP_DB_PASSWORD", password)
    monkeypatch.setenv("POSTGRES_PASSWORD", "never-use-the-admin-password")
    with pytest.raises(ValueError, match="FFIP_DB_PASSWORD"):
        database_url()


def test_compose_defaults_and_password_escaping(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "example:p%ss/@#'word"
    monkeypatch.delenv("FFIP_DB_HOST", raising=False)
    monkeypatch.delenv("FFIP_DB_PORT", raising=False)
    monkeypatch.setenv("FFIP_DB_PASSWORD", secret)

    url = database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "postgres"
    assert url.port == 5432
    assert url.database == "ffip"
    assert url.username == "ffip_owner"
    assert url.password == secret
    assert secret not in str(url)


def test_external_test_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FFIP_DB_HOST", "localhost")
    monkeypatch.setenv("FFIP_DB_PORT", "6543")
    monkeypatch.setenv("FFIP_DB_PASSWORD", "example")
    url = database_url()
    assert (url.host, url.port) == ("localhost", 6543)


@pytest.mark.parametrize("bad_port", ["", "abc", "0", "-1", "65536"])
def test_invalid_port(monkeypatch: pytest.MonkeyPatch, bad_port: str) -> None:
    monkeypatch.setenv("FFIP_DB_PASSWORD", "example")
    monkeypatch.setenv("FFIP_DB_PORT", bad_port)
    with pytest.raises(ValueError, match="FFIP_DB_PORT"):
        database_url()
