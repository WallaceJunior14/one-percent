import hashlib
import json
from pathlib import Path

import pytest

from one_percent import cli
from one_percent.history import cli as history_cli
from one_percent.history.postgres import HistorySchemaError, PostgresHistoryStore
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import FakeSite, publish_day


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> FakeSite:
    site = FakeSite({})
    monkeypatch.setattr(history_cli, "make_site_client", lambda url: site)
    return site


@pytest.fixture
def writer_env(monkeypatch: pytest.MonkeyPatch, writer_url: str) -> str:
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    return writer_url


def test_day_prints_the_published_json_exactly(
    migrated_database: TestDatabase,
    writer_env: str,
    tmp_path: Path,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> None:
    store = PostgresHistoryStore(writer_env)
    published = publish_day(store, tmp_path, "run-1")
    served = FakeSite({"latest.json": published})
    assert history_cli.confirm_with(store, served, wait_seconds=0) == "confirmed"
    capfdbinary.readouterr()

    assert cli.main(["history", "day", "2026-11-01"]) == 0

    assert capfdbinary.readouterr().out == published


def test_day_without_confirmed_version_fails_with_a_message(
    migrated_database: TestDatabase,
    writer_env: str,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> None:
    assert cli.main(["history", "day", "2026-11-01"]) == 1

    captured = capfdbinary.readouterr()
    assert captured.out == b""
    assert b"2026-11-01" in captured.err


def test_confirm_marks_the_day_the_site_serves(
    migrated_database: TestDatabase,
    writer_env: str,
    served: FakeSite,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    published = publish_day(PostgresHistoryStore(writer_env), tmp_path, "run-1")
    served.files["latest.json"] = published

    assert cli.main(["history", "confirm", "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == {"status": "confirmed"}
    assert cli.main(["history", "confirm", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "already_confirmed"}


def test_confirm_fails_after_the_wait_limit(
    migrated_database: TestDatabase, writer_env: str, served: FakeSite, tmp_path: Path
) -> None:
    publish_day(PostgresHistoryStore(writer_env), tmp_path, "run-1")
    served.files["latest.json"] = b"antigo"

    assert cli.main(["history", "confirm", "--wait-seconds", "0"]) == 1


def test_import_site_reports_what_it_imported(
    migrated_database: TestDatabase,
    writer_env: str,
    served: FakeSite,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    published = publish_day(PostgresHistoryStore(writer_env), tmp_path, "run-1")
    other = published.replace(b"2026-11-01T08:00:00Z", b"2026-11-01T08:30:00Z")
    served.files["daily/2026-11-01.json"] = other
    assert hashlib.sha256(other).hexdigest() != hashlib.sha256(published).hexdigest()

    code = cli.main(["history", "import-site", "--json", "--today", "2026-11-01"])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["imported"] == ["2026-11-01"]


def test_commands_need_the_database_address(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("HISTORY_DATABASE_URL", raising=False)

    assert cli.main(["history", "day", "2026-11-01"]) == 2

    assert "HISTORY_DATABASE_URL" in capsys.readouterr().err


def test_database_errors_do_not_expose_the_address(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", "postgresql://u:segredo123@host.invalid:5432/db")

    assert cli.main(["history", "day", "2026-11-01"]) == 1

    output = capsys.readouterr()
    assert "segredo123" not in output.out + output.err
    assert "host.invalid" not in output.out + output.err


def test_failure_message_names_the_cause_without_promising_logs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", "postgresql://u:segredo123@host.invalid:5432/db")

    def outdated(*args: object) -> int:
        raise HistorySchemaError("o banco está na revisão 0002 e o código espera a 0003")

    monkeypatch.setitem(history_cli._COMMANDS, "day", outdated)

    assert cli.main(["history", "day", "2026-11-01"]) == 1

    error = capsys.readouterr().err
    assert "revisão 0002" in error  # a mensagem do esquema não traz segredo
    assert "logs" not in error


def test_unknown_failure_shows_only_the_error_type(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", "postgresql://u:segredo123@host.invalid:5432/db")

    def broken(*args: object) -> int:
        raise OSError("falha em postgresql://u:segredo123@host.invalid")

    monkeypatch.setitem(history_cli._COMMANDS, "day", broken)

    assert cli.main(["history", "day", "2026-11-01"]) == 1

    error = capsys.readouterr().err
    assert "OSError" in error and "segredo123" not in error and "logs" not in error
