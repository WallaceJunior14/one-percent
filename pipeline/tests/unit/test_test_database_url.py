import pytest

from tests.database_url import (
    MissingTestDatabaseError,
    UnsafeTestDatabaseError,
    read_test_database_url,
)

LOCAL_URL = "postgresql://postgres:postgres@127.0.0.1:54329/postgres"


def test_returns_local_url() -> None:
    assert read_test_database_url({"TEST_DATABASE_URL": LOCAL_URL}) == LOCAL_URL


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_accepts_loopback_hosts(host: str) -> None:
    url = f"postgresql://u:p@{host}:5432/db"

    assert read_test_database_url({"TEST_DATABASE_URL": url}) == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@ep-cool-name.neon.tech/db",
        "postgresql://u:p@10.0.0.5/db",
        "postgresql://u:p@/db",
    ],
)
def test_refuses_non_local_host_without_leaking_the_url(url: str) -> None:
    with pytest.raises(UnsafeTestDatabaseError) as error:
        read_test_database_url({"TEST_DATABASE_URL": url})

    assert "u:p" not in str(error.value)


def test_missing_variable_is_none_locally() -> None:
    assert read_test_database_url({}) is None


def test_missing_variable_is_an_error_in_ci() -> None:
    with pytest.raises(MissingTestDatabaseError):
        read_test_database_url({"CI": "true"})


def test_only_reads_test_database_url() -> None:
    assert read_test_database_url({"HISTORY_DATABASE_URL": "postgresql://u:p@x/db"}) is None
