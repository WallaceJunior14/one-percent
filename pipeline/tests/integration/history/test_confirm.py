import hashlib
from pathlib import Path

from sqlalchemy import text

from one_percent.history.confirm import Waiting, confirm_hash, confirm_latest, has_pending_days
from one_percent.history.database import create_history_engine
from one_percent.history.postgres import PostgresHistoryStore
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import publish_day


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _publications(database: TestDatabase) -> list[tuple[str, object]]:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text("select confirmed_hash, confirmed_at from publications order by day_id")
        ).all()
    engine.dispose()
    return [(row[0], row[1]) for row in rows]


def test_confirms_day_with_same_hash(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path, "run-1")

    assert confirm_hash(store, _sha(published)) == "confirmed"

    [(confirmed_hash, _)] = _publications(migrated_database)
    assert confirmed_hash == _sha(published)


def test_does_not_confirm_unpublished_day(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path, "run-1")

    # O site ainda serve outro conteúdo (ou o dia gravado nunca chegou ao Pages).
    assert confirm_hash(store, _sha(published + b" ")) == "unknown"
    assert _publications(migrated_database) == []


def test_confirming_twice_changes_nothing(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    digest = _sha(publish_day(store, tmp_path, "run-1"))
    confirm_hash(store, digest)
    first = _publications(migrated_database)

    assert confirm_hash(store, digest) == "already_confirmed"
    assert _publications(migrated_database) == first


class Clock:
    """Relógio falso: `sleep` só avança o tempo."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def waiting(self, timeout: float = 300, interval: float = 15) -> Waiting:
        return Waiting(timeout, interval, clock=lambda: self.now, sleep=self.sleep)


def test_waits_for_pages_to_serve_the_new_day(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path, "run-1")
    served = iter([b"antigo", b"antigo", published])
    clock = Clock()

    status = confirm_latest(store, lambda: next(served), clock.waiting())

    assert status == "confirmed"
    assert clock.sleeps == [15, 15]


def test_keeps_waiting_while_pages_serves_yesterdays_confirmed_day(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    yesterday = publish_day(store, tmp_path / "d0", "run-1", days=0)
    assert confirm_hash(store, _sha(yesterday)) == "confirmed"
    today = publish_day(store, tmp_path / "d1", "run-2", days=1)
    served = iter([yesterday, yesterday, today])  # o Pages demora a trocar o latest.json
    clock = Clock()

    status = confirm_latest(store, lambda: next(served), clock.waiting())

    assert status == "confirmed"
    assert clock.sleeps == [15, 15]
    assert [h for h, _ in _publications(migrated_database)] == [_sha(yesterday), _sha(today)]


def test_not_published_day_is_not_pending(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path, "run-1")
    assert has_pending_days(store)  # execução gerada e ainda não confirmada
    engine = create_history_engine(migrated_database.admin_url)
    with engine.begin() as connection:
        connection.execute(text("update run_results set status = 'not_published'"))
    engine.dispose()

    # `not_published` nunca chega ao site: esperar por ele só gasta tempo.
    assert not has_pending_days(store)


def test_gives_up_after_the_wait_limit_without_confirming(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path, "run-1")
    clock = Clock()

    status = confirm_latest(store, lambda: b"antigo", clock.waiting())

    assert status == "timeout"
    assert sum(clock.sleeps) <= 300
    assert _publications(migrated_database) == []


def test_does_not_wait_when_no_recent_day_is_pending(
    migrated_database: TestDatabase, writer_url: str
) -> None:
    store = PostgresHistoryStore(writer_url)
    clock = Clock()

    assert confirm_latest(store, lambda: b"qualquer", clock.waiting()) == "unknown"
    assert confirm_latest(store, lambda: None, clock.waiting()) == "unavailable"
    assert clock.sleeps == []
