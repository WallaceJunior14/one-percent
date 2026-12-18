"""Texto de fontes externas é impresso sem caracteres de controle (SEC-013)."""

import argparse
from datetime import date

import pytest

from one_percent.history import report_commands
from one_percent.history.queries import DayVersion, VersionCard
from one_percent.history.report_commands import printable
from one_percent.history.reviews import SampleCard
from one_percent.history.search import SearchHit

EVIL = "a\x1b[2Jb\x1b]0;preso\x07c\r\nd\u202ee"


def test_printable_replaces_control_characters_and_keeps_text() -> None:
    assert printable(EVIL) == "a?[2Jb?]0;preso?c??d?e"
    assert printable("Notícia: ação rápida – 日本語") == "Notícia: ação rápida – 日本語"


def test_search_prints_titles_without_control_characters(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hit = SearchHit(
        "item", date(2026, 11, 1), EVIL, "https://x.test/\x1b[31m", "src\x1b", "a", "b", "news",
        "no_summary", "resumo",
    )  # fmt: skip
    monkeypatch.setattr(report_commands, "search_history", lambda *args: [hit])
    args = argparse.Namespace(
        json=False, term="x", since=None, until=None, area=None, subarea=None, source=None,
        item_type=None, decision=None, status=None, limit=5,
    )  # fmt: skip

    report_commands._search(args, object(), {})  # type: ignore[arg-type]

    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out and "\r" not in out
    assert out.count("\n") == 1  # uma linha por resultado
    assert "a?[2Jb" in out


def test_sample_prints_titles_without_control_characters(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    card = SampleCard(1, "c", date(2026, 11, 1), EVIL, "https://x.test", "tech", "news", "m")
    monkeypatch.setattr(report_commands, "sample_cards", lambda *args: [card])
    args = argparse.Namespace(json=False, week=date(2026, 11, 1), size=3)

    report_commands._sample(args, object(), {})  # type: ignore[arg-type]

    out = capsys.readouterr().out
    assert "\x1b" not in out and out.count("\n") == 1


def test_versions_print_card_titles_without_control_characters() -> None:
    from datetime import UTC, datetime

    version = DayVersion(
        "run-1", None, "schedule", datetime(2026, 11, 1, tzinfo=UTC), "generated", "m", 0.1, True,
        (VersionCard(1, "c", EVIL, "tech"),),
    )  # fmt: skip

    lines = report_commands._version_columns(version)

    assert all("\x1b" not in line and "\n" not in line for line in lines)
