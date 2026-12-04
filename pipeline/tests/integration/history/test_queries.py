import hashlib
from datetime import date
from pathlib import Path

from one_percent.history.confirm import confirm_hash
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import published_day
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import publish_day

DAY = date(2026, 11, 1)


def _confirm(store: PostgresHistoryStore, published: bytes) -> None:
    assert confirm_hash(store, hashlib.sha256(published).hexdigest()) == "confirmed"


def test_returns_day_removed_from_public_site(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path, "run-1")
    _confirm(store, published)
    (tmp_path / "daily" / f"{DAY}.json").unlink()
    (tmp_path / "latest.json").unlink()

    assert published_day(store, DAY) == published.decode()


def test_returns_the_latest_confirmed_version_of_a_day(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    first = publish_day(store, tmp_path / "a", "run-1")
    _confirm(store, first)
    second = publish_day(store, tmp_path / "b", "run-2")
    _confirm(store, second)
    publish_day(store, tmp_path / "c", "run-3")  # gravada, mas nunca chegou ao site

    assert published_day(store, DAY) == second.decode()


def test_ignores_days_that_were_never_confirmed(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path, "run-1")

    assert published_day(store, DAY) is None
    assert published_day(store, date(2020, 1, 1)) is None
