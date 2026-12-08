import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from one_percent import cli
from one_percent.history.confirm import confirm_hash
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import (
    day_versions,
    operation_by_day,
    published_day,
    source_health,
)
from one_percent.history.records import RunOutcome, RunStart
from one_percent.sources.collect import SourceFailure
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import SpySummarizer, publish_day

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


def _record(
    store: PostgresHistoryStore,
    day: int,
    failed: dict[str, str] | None = None,
    external_id: str | None = None,
    status: str = "generated",
) -> None:
    run = RunStart(external_id or f"run-{day}", "schedule", DAY + timedelta(days=day), "0.1.0")
    failures = tuple(SourceFailure(source, reason, 3) for source, reason in (failed or {}).items())
    store.finish_run(run, RunOutcome(status=status, source_failures=failures))  # type: ignore[arg-type]


def test_counts_consecutive_source_failures(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, 0, {"arxiv": "timeout", "gap": "http 500"})
    _record(store, 1, {"gap": "http 500"})
    _record(store, 2, {"arxiv": "timeout"})
    _record(store, 3, {"arxiv": "http 503"}, external_id="run-3a")
    _record(store, 3, {"arxiv": "http 503"}, external_id="run-3b")  # repetição não soma
    _record(store, 4, status="skipped")  # puladas não contam

    health = {entry.source_id: entry for entry in source_health(store, since=DAY)}

    assert health["arxiv"].consecutive_days == 2
    assert health["gap"].consecutive_days == 0
    assert health["arxiv"].total_failures == 4
    latest = health["arxiv"].failures[0]
    assert (latest.external_id, latest.content_date, latest.reason) == (
        "run-3b",
        DAY + timedelta(days=3),
        "http 503",
    )
    assert health["gap"].failures[-1].attempts == 3


def test_summarizes_operation_by_day(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path / "a", "run-1")
    publish_day(store, tmp_path / "b", "run-2", days=1)

    summary = operation_by_day(store, DAY, DAY + timedelta(days=1))

    assert [day.content_date for day in summary] == [DAY, DAY + timedelta(days=1)]
    first = summary[0]
    assert first.external_id == "run-1"
    assert first.status == "generated"
    assert sum(first.collected_by_source.values()) > 0
    assert "card" not in first.discarded_by_reason
    assert sum(first.cards_by_area.values()) == len(json.loads(published)["cards"])
    assert first.shortened >= 0
    assert first.alerts == ()


def test_sources_and_ops_commands_print_json(
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, 0, {"arxiv": "timeout"})
    publish_day(store, tmp_path, "run-pub", days=1)
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    window = ["--today", "2026-11-02"]

    assert cli.main(["history", "sources", "--json", *window]) == 0
    [entry] = json.loads(capsys.readouterr().out)["sources"]
    assert entry["source_id"] == "arxiv"
    assert entry["failures"][0]["content_date"] == "2026-11-01"

    assert cli.main(["history", "ops", "--json", "--from", "2026-11-01", *window]) == 0
    days = json.loads(capsys.readouterr().out)["days"]
    assert [day["content_date"] for day in days] == ["2026-11-01", "2026-11-02"]

    assert cli.main(["history", "sources", *window]) == 0
    assert "arxiv" in capsys.readouterr().out
    assert cli.main(["history", "ops", *window]) == 0
    assert "2026-11-02" in capsys.readouterr().out


def test_compares_versions_of_a_day(
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = PostgresHistoryStore(writer_url)
    original = publish_day(store, tmp_path, "run-1")
    _confirm(store, original)
    monkeypatch.setattr(cli, "make_summarizer", lambda args, settings: SpySummarizer(0.5))
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    assert cli.main(["reprocess", "run-1"]) == 0
    capsys.readouterr()

    first, second = day_versions(store, DAY)

    assert (first.external_id, first.origin_external_id, first.confirmed) == ("run-1", None, True)
    assert (second.origin_external_id, second.trigger, second.confirmed) == (
        "run-1",
        "reprocess",
        False,
    )
    assert (first.model, second.model) == ("fake", "outro-modelo")
    assert (first.cost_usd, second.cost_usd) == (0.0, 0.5)
    assert [c.card_id for c in first.cards] == [c["id"] for c in json.loads(original)["cards"]]
    assert len(second.cards) == len(first.cards)

    assert cli.main(["history", "versions", "2026-11-01", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [v["cost_usd"] for v in payload["versions"]] == [0.0, 0.5]
    assert cli.main(["history", "versions", "2026-11-01"]) == 0
    text = capsys.readouterr().out
    assert "run-1" in text and "outro-modelo" in text and " | " in text
    assert cli.main(["history", "versions", "2020-01-01"]) == 1
