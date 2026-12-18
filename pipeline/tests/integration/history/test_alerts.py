"""Alertas de cota e de fonte que falha seguido (RNF-202, RF-206)."""

import json
from datetime import date, timedelta

import pytest

from one_percent import cli
from one_percent.config.settings import HistorySettings
from one_percent.history.alerts import (
    Alert,
    collect_alerts,
    failing_sources,
    format_warning,
    quota_alert,
)
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import source_health
from one_percent.history.records import RunOutcome, RunStart
from one_percent.sources.collect import SourceFailure
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.test_history_failures import DEAD_URL, PASSWORD

MIB = 1024 * 1024
SETTINGS = HistorySettings(quota_mb=1000, quota_alert_ratio=0.8)
FIRST_DAY = date(2026, 12, 1)


def _record(
    store: PostgresHistoryStore,
    day: int,
    failed: tuple[str, ...] = (),
    status: str = "generated",
    external_id: str | None = None,
    origin: str | None = None,
) -> None:
    run = RunStart(
        external_id or f"run-{day}",
        "schedule" if origin is None else "reprocess",
        FIRST_DAY + timedelta(days=day),
        "0.1.0",
        origin_external_id=origin,
    )
    failures = tuple(SourceFailure(source, "timeout", 3) for source in failed)
    store.finish_run(run, RunOutcome(status=status, source_failures=failures))  # type: ignore[arg-type]


def test_warns_at_quota_ratio() -> None:
    assert quota_alert(799 * MIB, SETTINGS) is None

    alert = quota_alert(800 * MIB, SETTINGS)

    assert alert is not None
    assert alert.kind == "quota"
    assert "800" in alert.message
    assert "1000" in alert.message
    assert "80%" in alert.message
    assert quota_alert(1000 * MIB, SETTINGS) is not None


def test_warns_after_three_consecutive_failures(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, 0, failed=("arxiv", "rss-a"))
    _record(store, 1, failed=("arxiv",))
    _record(store, 2, failed=("arxiv", "rss-b"))

    sources = failing_sources(store, streak=3)

    assert sources == ["arxiv"]


def test_two_failures_or_a_success_in_between_do_not_warn(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, 0, failed=("gap", "two-only"))
    _record(store, 1, failed=("gap", "two-only"))
    _record(store, 2, failed=())
    _record(store, 3, failed=("gap",))

    assert failing_sources(store, streak=3) == []


def test_reruns_of_the_same_day_count_once_and_skipped_runs_are_ignored(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, 0, failed=("arxiv",))
    _record(store, 1, failed=("arxiv",), external_id="run-1a")
    _record(store, 1, failed=("arxiv",), external_id="run-1b")
    _record(store, 2, status="skipped")

    assert failing_sources(store, streak=3) == []


def test_a_reprocessing_does_not_erase_the_failures_of_its_day(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    for day in range(3):
        _record(store, day, failed=("arxiv",))
    # Reprocessar não coleta: não tem falhas de fonte e não deve apagar as do dia 2 (CR-004).
    _record(store, 2, external_id="reprocess-2", origin="run-2")

    assert failing_sources(store, streak=3) == ["arxiv"]
    health = {h.source_id: h.consecutive_days for h in source_health(store, FIRST_DAY)}
    assert health == {"arxiv": 3}  # as duas consultas concordam


def test_collects_quota_and_source_alerts_together(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    for day in range(3):
        _record(store, day, failed=("arxiv",))
    settings = HistorySettings(quota_mb=1, quota_alert_ratio=0.8)

    alerts = collect_alerts(store, settings)

    # O banco de teste vazio já passa de 80% de 1 MB.
    assert sorted(a.kind for a in alerts) == ["quota", "source_failures"]
    assert any("arxiv" in a.message for a in alerts)


def test_formats_a_github_actions_warning() -> None:
    assert format_warning(Alert("quota", "banco quase cheio")) == "::warning::banco quase cheio"
    assert format_warning(Alert("quota", "a\nb")) == "::warning::a b"


def test_alerts_command_prints_warnings_and_never_fails(
    migrated_database: TestDatabase,
    writer_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = PostgresHistoryStore(writer_url)
    for day in range(3):
        _record(store, day, failed=("arxiv",))
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)

    assert cli.main(["history", "alerts"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("::warning::")
    assert "arxiv" in printed

    assert cli.main(["history", "alerts", "--json"]) == 0
    [alert] = json.loads(capsys.readouterr().out)["alerts"]
    assert alert["kind"] == "source_failures"


def test_alerts_command_does_not_fail_when_the_database_is_down(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", DEAD_URL)

    assert cli.main(["history", "alerts"]) == 0

    output = capsys.readouterr()
    assert "::warning::" in output.out
    assert PASSWORD not in output.out + output.err
