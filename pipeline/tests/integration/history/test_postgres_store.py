import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, text

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.history.database import create_history_engine
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import DayRecord, RunOutcome, RunStart
from one_percent.pipeline import RunReport, collect_stage, process_stage, run_pipeline
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW
from tests.fake_sources import FakeSource, sources_covering_all_areas
from tests.integration.history.conftest import TestDatabase

CONFIG = load_config()
SETTINGS = PipelineSettings()


def _start(external_id: str, now_offset_days: int = 0) -> RunStart:
    day = (NOW + timedelta(days=now_offset_days)).date()
    return RunStart(external_id, "schedule", day, "0.1.0", {"fake": True})


def _run(
    url: str,
    out: Path,
    external_id: str,
    days: int = 0,
    sources: list[FakeSource] | None = None,
) -> RunReport:
    store = PostgresHistoryStore(url)
    report = run_pipeline(
        CONFIG,
        SETTINGS,
        sources or sources_covering_all_areas(CONFIG),
        FakeSummarizer(),
        NOW + timedelta(days=days),
        out,
        history=store,
        run=_start(external_id, days),
    )
    return report


def _count(database: TestDatabase, table: str) -> int:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        value = connection.scalar(text(f"select count(*) from {table}"))  # noqa: S608 - tabelas fixas do teste
    engine.dispose()
    return int(value or 0)


def _scalar(database: TestDatabase, sql: str) -> object:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        value = connection.scalar(text(sql))
    engine.dispose()
    return value


def test_stores_complete_run(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    report = _run(writer_url, tmp_path, "run-1")

    assert report.published
    assert _scalar(migrated_database, "select status from run_results") == "generated"
    assert _scalar(migrated_database, "select card_count from run_results") == report.cards
    assert _scalar(migrated_database, "select collected_count from run_results") == report.collected
    assert _count(migrated_database, "observations") == report.collected
    assert _count(migrated_database, "published_cards") == report.cards
    assert _count(migrated_database, "summaries") == report.selected
    assert (
        _scalar(
            migrated_database,
            "select count(*) from published_cards where summary_id is null or content_id is null",
        )
        == 0
    )
    assert (
        _scalar(migrated_database, "select count(*) from observations where decision = 'card'")
        == report.cards
    )
    assert _count(migrated_database, "days") == 1
    # Cada card aponta para o resumo do seu próprio item (ordem do insert em lote).
    mismatched = (
        "select count(*) from published_cards c join summaries s on s.id = c.summary_id "
        "where s.item_id <> c.item_id"
    )
    assert _scalar(migrated_database, mismatched) == 0


def test_same_item_on_two_days_keeps_one_identity(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    sources = sources_covering_all_areas(CONFIG)
    _run(writer_url, tmp_path / "a", "run-1", 0, sources)
    items_after_first = _count(migrated_database, "items")
    contents_after_first = _count(migrated_database, "item_contents")

    _run(writer_url, tmp_path / "b", "run-2", 1, sources)

    assert _count(migrated_database, "items") == items_after_first
    assert _count(migrated_database, "item_contents") == contents_after_first
    assert _count(migrated_database, "runs") == 2
    assert _count(migrated_database, "observations") == 2 * items_after_first
    cards = _count(migrated_database, "published_cards") // 2
    distinct_cards = _scalar(
        migrated_database, "select count(distinct item_id) from published_cards"
    )
    assert distinct_cards == cards


def test_stored_day_is_identical_to_published_file(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    _run(writer_url, tmp_path, "run-1")

    published = (tmp_path / "latest.json").read_text(encoding="utf-8")
    stored = _scalar(migrated_database, "select content from days")

    assert stored == published
    assert json.loads(str(stored))["date"] == "2026-11-01"


def test_rolls_back_partial_result(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    run = _start("run-1")
    store.begin_run(run)
    sources = sources_covering_all_areas(CONFIG)
    collected = collect_stage(CONFIG, sources, NOW)
    result = process_stage(CONFIG, SETTINGS, collected.items, FakeSummarizer(), NOW)
    day = DayRecord.from_rendered(result.day, json.dumps(result.day), ())
    broken = RunOutcome(
        status="exploded",  # type: ignore[arg-type]
        decisions=result.decisions,
        day=day,
    )

    with pytest.raises(Exception, match="status"):
        store.finish_run(run, broken)

    for table in ("items", "item_contents", "observations", "days", "run_results"):
        assert _count(migrated_database, table) == 0
    assert [r.status for r in store.list_runs()] == ["interrupted"]


def _statements_sent(url: str, out: Path, sources: list[FakeSource], external_id: str) -> int:
    store = PostgresHistoryStore(url)
    sent: list[str] = []
    event.listen(store.engine, "before_cursor_execute", lambda *args: sent.append(args[2]))
    run_pipeline(
        CONFIG,
        SETTINGS,
        sources,
        FakeSummarizer(),
        NOW,
        out,
        history=store,
        run=_start(external_id),
    )
    return len(sent)


def test_statement_count_does_not_grow_with_the_number_of_summaries(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    few = sources_covering_all_areas(CONFIG)
    many = [*few, *sources_covering_all_areas(CONFIG), *sources_covering_all_areas(CONFIG)]

    small = _statements_sent(writer_url, tmp_path / "a", few, "run-few")
    large = _statements_sent(writer_url, tmp_path / "b", many, "run-many")

    assert _count(migrated_database, "summaries") > 100
    assert small == large


def test_failed_run_keeps_collected_items_and_decisions(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    class Failing:
        def summarize(self, items: object) -> object:
            raise RuntimeError("lote cancelado")

    with pytest.raises(RuntimeError):
        run_pipeline(
            CONFIG,
            SETTINGS,
            sources_covering_all_areas(CONFIG),
            Failing(),  # type: ignore[arg-type]
            NOW,
            tmp_path,
            history=PostgresHistoryStore(writer_url),
            run=_start("run-1"),
        )

    assert _scalar(migrated_database, "select status from run_results") == "failed"
    assert _count(migrated_database, "observations") == _scalar(
        migrated_database, "select collected_count from run_results"
    )
    assert _scalar(
        migrated_database, "select count(*) from observations where decision = 'no_summary'"
    )
    assert _scalar(migrated_database, "select summarized_count from run_results") is None
    assert _count(migrated_database, "days") == 0
