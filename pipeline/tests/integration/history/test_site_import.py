from datetime import date
from pathlib import Path

from sqlalchemy import text

from one_percent.history.database import create_history_engine
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.site_import import import_site
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import FakeSite, publish_day, site_files

TODAY = date(2026, 11, 1)
PATH = f"daily/{TODAY.isoformat()}.json"


def _import(store: PostgresHistoryStore, site: FakeSite, retention_days: int = 7):  # type: ignore[no-untyped-def]
    return import_site(store, site, TODAY, retention_days, pipeline_version="0.1.0")


def _rows(database: TestDatabase, sql: str) -> list[tuple[object, ...]]:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        rows = [tuple(row) for row in connection.execute(text(sql)).all()]
    engine.dispose()
    return rows


def _count(database: TestDatabase, table: str) -> int:
    return int(_rows(database, f"select count(*) from {table}")[0][0])  # type: ignore[call-overload]  # noqa: S608


def test_imports_published_days(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    files = site_files(tmp_path, [-2, -1, 0])
    site = FakeSite(files)

    report = _import(PostgresHistoryStore(writer_url), site)

    assert report.imported == (date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1))
    assert report.failed == ()
    # Todas as datas da janela são tentadas; o 404 é normal.
    assert len(site.requested) == 8
    stored = {
        f"daily/{day}.json": content.encode()
        for day, content in _rows(migrated_database, "select content_date::text, content from days")
    }
    assert stored == files
    assert _count(migrated_database, "publications") == 3
    [(trigger,)] = _rows(migrated_database, "select distinct trigger from runs")
    assert trigger == "import-site"
    # Dias importados não têm resumo nem item de origem.
    [(with_origin,)] = _rows(
        migrated_database,
        "select count(*) from published_cards where summary_id is not null "
        "or content_id is not null",
    )
    assert with_origin == 0
    assert _count(migrated_database, "published_cards") > 0


def test_importing_twice_does_not_duplicate(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    site = FakeSite(site_files(tmp_path, [-1, 0]))
    _import(store, site)
    before = {t: _count(migrated_database, t) for t in ("runs", "days", "publications", "items")}

    report = _import(store, site)

    assert report.imported == ()
    assert report.already_recorded == (date(2026, 10, 31), date(2026, 11, 1))
    assert {t: _count(migrated_database, t) for t in before} == before


def test_skips_days_already_recorded(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path / "recorded", "run-1")
    site = FakeSite({PATH: (tmp_path / "recorded" / PATH).read_bytes()})

    report = _import(store, site)

    assert report.imported == ()
    assert report.already_recorded == (TODAY,)
    assert _count(migrated_database, "runs") == 1
    assert _count(migrated_database, "days") == 1


def test_imports_published_version_that_history_missed(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    # O banco gravou uma versão do dia, mas o site serve outra (a gravação da 2ª falhou).
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path / "recorded", "run-1")
    recorded = (tmp_path / "recorded" / PATH).read_bytes()
    served = recorded.replace(b"2026-11-01T08:00:00Z", b"2026-11-01T08:30:00Z")
    assert served != recorded

    report = _import(store, FakeSite({PATH: served}))

    assert report.imported == (TODAY,)
    assert _count(migrated_database, "days") == 2


def test_reports_invalid_and_unreadable_days_and_keeps_going(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    files = site_files(tmp_path, [-1, 0])
    files["daily/2026-10-30.json"] = b"nao e json"
    files["daily/2026-10-29.json"] = files["daily/2026-10-31.json"]  # data diferente da do nome
    site = FakeSite(files, failing=frozenset({"daily/2026-10-28.json"}))

    report = _import(PostgresHistoryStore(writer_url), site)

    assert report.imported == (date(2026, 10, 31), date(2026, 11, 1))
    assert report.invalid == (date(2026, 10, 29), date(2026, 10, 30))
    assert report.failed == (date(2026, 10, 28),)
