"""Exportação do histórico inteiro em JSON Lines, sem depender do serviço (RF-214)."""

import hashlib
import io
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from one_percent import cli
from one_percent.history.confirm import confirm_hash
from one_percent.history.export import export_all, export_table
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.schema import card_reviews, days, metadata
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import publish_day


def _read(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _store_with_a_confirmed_day(
    writer_url: str, tmp_path: Path
) -> tuple[PostgresHistoryStore, bytes]:
    store = PostgresHistoryStore(writer_url)
    published = publish_day(store, tmp_path / "site", "run-1")
    assert confirm_hash(store, hashlib.sha256(published).hexdigest()) == "confirmed"
    return store, published


def test_exports_every_table_as_json_lines(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store, published = _store_with_a_confirmed_day(writer_url, tmp_path)
    target = tmp_path / "export"

    counts = export_all(store, target)

    assert set(counts) == {table.name for table in metadata.sorted_tables}
    assert sorted(path.name for path in target.iterdir()) == sorted(
        f"{table.name}.jsonl" for table in metadata.sorted_tables
    )
    with store.engine.connect() as connection:
        for table in metadata.sorted_tables:
            rows = _read(target / f"{table.name}.jsonl")
            assert len(rows) == connection.scalar(select(func.count()).select_from(table))
            assert counts[table.name] == len(rows)
            assert all(set(row) == {column.name for column in table.columns} for row in rows)
    assert counts[card_reviews.name] == 0
    assert counts[days.name] == 1
    [day] = _read(target / "days.jsonl")
    assert day["content"] == published.decode()  # o JSON publicado, byte a byte
    assert day["content_date"] == "2026-11-01"
    [result] = _read(target / "run_results.jsonl")
    assert isinstance(result["cost_usd"], str)  # decimal sem perda de precisão
    assert "history_writer" not in json.dumps(day) + json.dumps(result)


def test_exports_one_table_to_a_stream(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store, _ = _store_with_a_confirmed_day(writer_url, tmp_path)
    stream = io.StringIO()

    assert export_table(store, days, stream) == 1

    assert json.loads(stream.getvalue())["content_date"] == "2026-11-01"
    assert stream.getvalue().endswith("\n")


def test_export_command(
    migrated_database: TestDatabase,
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _store_with_a_confirmed_day(writer_url, tmp_path)
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    target = tmp_path / "out"

    assert cli.main(["history", "export", "--out", str(target), "--json"]) == 0
    counts = json.loads(capsys.readouterr().out)["tables"]
    assert counts["days"] == 1
    assert (target / "days.jsonl").exists()

    assert cli.main(["history", "export", "--table", "days"]) == 0
    printed = capsys.readouterr()
    assert json.loads(printed.out)["content_date"] == "2026-11-01"
    assert "test-writer-pw" not in printed.out + printed.err

    assert cli.main(["history", "export"]) == 2
    with pytest.raises(SystemExit) as invalid:
        cli.main(["history", "export", "--table", "inexistente"])
    assert invalid.value.code == 2
