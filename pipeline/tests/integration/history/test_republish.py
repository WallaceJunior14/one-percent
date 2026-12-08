import json
from datetime import datetime
from pathlib import Path

import anthropic
import pytest
from sqlalchemy import text

from one_percent import cli
from one_percent.history.postgres import PostgresHistoryStore
from tests.factories import NOW
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import SpySummarizer, publish_day

PREVIOUS = b'{"date":"2026-10-31"}'


@pytest.fixture
def version(
    migrated_database: TestDatabase,
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """O `external_id` de uma nova versão (reprocessada) do dia 2026-11-01, ainda não publicada."""
    store = PostgresHistoryStore(writer_url)
    publish_day(store, tmp_path / "original", "run-1")
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    monkeypatch.setattr(cli, "make_summarizer", lambda args, settings: SpySummarizer(0.1))
    assert cli.main(["reprocess", "run-1"]) == 0
    with store.engine.connect() as connection:
        external_id = connection.scalar(
            text("select external_id from runs where trigger = 'reprocess'")
        )
    monkeypatch.undo()  # `reprocess` precisava do summarizer; a republicação não
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    return str(external_id)


def _site(tmp_path: Path) -> Path:
    site = tmp_path / "site"
    site.mkdir()
    (site / "latest.json").write_bytes(PREVIOUS)
    return site


def _republish(version: str, site: Path, now: datetime, *extra: str) -> int:
    return cli.main(["republish", version, "--out", str(site), "--now", now.isoformat(), *extra])


def test_publishes_the_stored_version_of_the_current_day(version: str, tmp_path: Path) -> None:
    site = _site(tmp_path)

    assert _republish(version, site, NOW) == 0

    published = json.loads((site / "latest.json").read_text(encoding="utf-8"))
    assert published["date"] == "2026-11-01"
    assert (site / "daily" / "2026-11-01.json").read_bytes() == (site / "latest.json").read_bytes()


def test_rejects_past_day(version: str, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    site = _site(tmp_path)

    assert _republish(version, site, datetime.fromisoformat("2026-11-02T08:00:00+00:00")) == 2

    assert (site / "latest.json").read_bytes() == PREVIOUS
    assert not (site / "daily").exists()
    assert "2026-11-01" in caplog.text


def test_applies_minimum_rule(version: str, tmp_path: Path) -> None:
    site = _site(tmp_path)
    settings = tmp_path / "strict.yaml"
    settings.write_text("content:\n  min_cards:\n    total: 999\n", encoding="utf-8")

    assert _republish(version, site, NOW, "--settings", str(settings)) == 1

    assert (site / "latest.json").read_bytes() == PREVIOUS
    assert not (site / "daily").exists()


def test_does_not_call_the_llm(
    version: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("a republicação não pode chamar o LLM")

    monkeypatch.setattr(cli, "make_summarizer", forbidden)
    monkeypatch.setattr(anthropic, "Anthropic", forbidden)
    monkeypatch.setattr(cli, "build_sources", forbidden)

    assert _republish(version, _site(tmp_path), NOW) == 0


def test_fails_for_an_unknown_run(version: str, tmp_path: Path) -> None:
    assert _republish("nao-existe", _site(tmp_path), NOW) == 1
