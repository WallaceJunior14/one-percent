"""`published_since`: os cards de dias confirmados, com o título original (spec 003, H4)."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.history.confirm import confirm_hash, content_digest
from one_percent.history.database import create_history_engine
from one_percent.history.migrate import upgrade
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import RunStart
from one_percent.history.site_import import import_site
from one_percent.history.store import NullHistoryStore
from one_percent.pipeline import run_pipeline
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW
from tests.fake_sources import FakeSource, sources_covering_all_areas
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import (
    FakeSite,
    _sources_at,
    publish_day,
    site_files,
)

CONFIG = load_config()
TODAY = NOW.date()


def _rows(database: TestDatabase, sql: str) -> list[tuple[object, ...]]:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        rows = [tuple(row) for row in connection.execute(text(sql)).all()]
    engine.dispose()
    return rows


def test_returns_only_confirmed_days_inside_the_range(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    confirmed = publish_day(store, tmp_path / "a", "run-a", days=-1)
    assert confirm_hash(store, content_digest(confirmed)) == "confirmed"
    publish_day(store, tmp_path / "b", "run-b", days=-2)  # gravado, nunca confirmado
    old = publish_day(store, tmp_path / "c", "run-c", days=-10)
    confirm_hash(store, content_digest(old))

    found = store.published_since(TODAY - timedelta(days=7), TODAY - timedelta(days=1))

    assert found is not None and len(found) >= 15
    assert {ref.content_date for ref in found} == {TODAY - timedelta(days=1)}


def test_uses_the_title_of_the_source_item(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path, "run-a", days=-1)
    confirm_hash(store, content_digest(published))
    # O card tem o título reescrito; o original está no item de origem.
    with create_history_engine(migrated_database.admin_url).begin() as connection:
        connection.execute(text("update published_cards set title = 'Título reescrito'"))

    found = store.published_since(TODAY - timedelta(days=7), TODAY - timedelta(days=1))

    source_titles = {row[0] for row in _rows(migrated_database, "select title from item_contents")}
    assert found is not None
    assert {ref.original_title for ref in found} <= source_titles
    assert all(ref.subarea_id and ref.url and ref.card_id for ref in found)


def test_imported_days_fall_back_to_the_card_title(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    site = FakeSite(site_files(tmp_path, [-1]))
    import_site(store, site, TODAY, 7, pipeline_version="0.1.0")

    found = store.published_since(TODAY - timedelta(days=7), TODAY - timedelta(days=1))

    expected = {
        row[0]
        for row in _rows(
            migrated_database, "select coalesce(original_title, title) from published_cards"
        )
    }
    assert found is not None and found
    assert {ref.original_title for ref in found} == expected


def test_null_store_has_nothing_to_compare() -> None:
    assert NullHistoryStore().published_since(date(2026, 11, 1), date(2026, 11, 2)) == ()


def _repeat_a_confirmed_card(url: str, tmp_path: Path) -> str:
    """Dois dias seguidos em que o segundo traz de novo um card do primeiro; devolve a URL dele."""
    store = PostgresHistoryStore(url)
    yesterday = NOW - timedelta(days=1)
    first_sources = _sources_at(yesterday)
    repeated = first_sources[0].fetch(yesterday)[0]
    first = run_pipeline(
        CONFIG,
        PipelineSettings(),
        first_sources,
        FakeSummarizer(),
        yesterday,
        tmp_path / "a",
        history=store,
        run=RunStart("run-a", "schedule", yesterday.date(), "0.1.0", {}),
    )
    assert first.published
    confirm_hash(store, content_digest((tmp_path / "a" / "latest.json").read_bytes()))
    today_sources = [
        *sources_covering_all_areas(CONFIG),
        FakeSource("again", [replace(repeated, published_at=repeated.published_at + timedelta(1))]),
    ]

    second = run_pipeline(
        CONFIG,
        PipelineSettings(),
        today_sources,
        FakeSummarizer(),
        NOW,
        tmp_path / "b",
        history=store,
        run=RunStart("run-b", "schedule", NOW.date(), "0.1.0", {}),
    )

    assert second.published
    return repeated.url


def test_second_day_leaves_out_the_confirmed_card_and_records_why(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    repeated_url = _repeat_a_confirmed_card(writer_url, tmp_path)

    [(url, decision, previous)] = _rows(
        migrated_database,
        "select c.url, o.decision, o.previous_date from observations o "
        "join item_contents c on c.id = o.content_id "
        "join runs r on r.id = o.run_id where r.external_id = 'run-b' "
        "and o.decision = 'already_published'",
    )
    assert (url, decision) == (repeated_url, "already_published")
    assert previous == TODAY - timedelta(days=1)
    assert _rows(
        migrated_database,
        "select compared_with_history from run_results join runs on runs.id = run_id "
        "where external_id = 'run-b'",
    ) == [(True,)]


def test_records_the_run_on_the_previous_schema_revision(
    test_database: TestDatabase, tmp_path: Path
) -> None:
    engine = create_history_engine(test_database.admin_url)
    with engine.connect() as connection:
        connection.execute(text("set role history_owner"))
        upgrade(connection, "0002")
    engine.dispose()

    repeated_url = _repeat_a_confirmed_card(test_database.admin_url, tmp_path)

    assert _rows(
        test_database,
        "select c.url from observations o join item_contents c on c.id = o.content_id "
        "where o.decision = 'already_published'",
    ) == [(repeated_url,)]
