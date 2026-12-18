import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

from one_percent import cli
from one_percent.history.confirm import confirm_hash
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.reviews import record_review, review_rates, sample_cards
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import SpySummarizer, publish_day

FIRST_WEEK = date(2026, 10, 26)
"""Segunda-feira da semana do dia 2026-11-01."""
SECOND_WEEK = date(2026, 11, 9)


@pytest.fixture
def store(
    migrated_database: TestDatabase,
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> PostgresHistoryStore:
    """Dois dias publicados e confirmados, em semanas e com modelos diferentes."""
    store = PostgresHistoryStore(writer_url)
    first = publish_day(store, tmp_path / "a", "run-1")
    second = publish_day(store, tmp_path / "b", "run-2", days=8, summarizer=SpySummarizer())
    for published in (first, second):
        assert confirm_hash(store, hashlib.sha256(published).hexdigest()) == "confirmed"
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)
    return store


def _cards_of(store: PostgresHistoryStore, run: str) -> list[int]:
    query = text(
        "select pc.id from published_cards pc join days d on d.id = pc.day_id "
        "join runs r on r.id = d.run_id where r.external_id = :run order by pc.position"
    )
    with store.engine.connect() as connection:
        return list(connection.scalars(query, {"run": run}))


def test_links_review_to_model(store: PostgresHistoryStore) -> None:
    [card, *_] = _cards_of(store, "run-2")

    review = record_review(store, card, "inaccurate", "número errado")

    assert (review.content_date, review.model, review.verdict) == (
        date(2026, 11, 9),
        "outro-modelo",
        "inaccurate",
    )
    with store.engine.connect() as connection:
        saved = connection.execute(
            text("select published_card_id, verdict, notes from card_reviews")
        ).one()
    assert tuple(saved) == (card, "inaccurate", "número errado")


def test_rejects_unknown_card_and_verdict(store: PostgresHistoryStore) -> None:
    with pytest.raises(LookupError):
        record_review(store, 999_999, "accurate", None)
    with pytest.raises(ValueError, match="veredito"):
        record_review(store, _cards_of(store, "run-1")[0], "talvez", None)


def test_draft_cards_cannot_be_reviewed(store: PostgresHistoryStore, tmp_path: Path) -> None:
    publish_day(store, tmp_path / "c", "run-3", days=16)  # gravado, mas nunca confirmado
    [draft, *_] = _cards_of(store, "run-3")

    with pytest.raises(LookupError, match="não foi publicado"):
        record_review(store, draft, "inaccurate", None)
    assert review_rates(store) == review_rates(store, until=date(2026, 11, 20))


def test_reports_rate_by_week_and_model(store: PostgresHistoryStore) -> None:
    first, second = _cards_of(store, "run-1"), _cards_of(store, "run-2")
    for card in first[:4]:
        record_review(store, card, "accurate", None)
    record_review(store, first[4], "inaccurate", None)
    record_review(store, second[0], "inaccurate", None)
    record_review(store, second[0], "accurate", "revisado de novo")  # vale a última avaliação
    record_review(store, second[1], "inaccurate", None)

    rates = {(row.week_start, row.model): row for row in review_rates(store)}

    assert set(rates) == {(FIRST_WEEK, "fake"), (SECOND_WEEK, "outro-modelo")}
    assert (rates[FIRST_WEEK, "fake"].reviewed, rates[FIRST_WEEK, "fake"].inaccurate) == (5, 1)
    assert rates[FIRST_WEEK, "fake"].rate == pytest.approx(0.2)
    assert (
        rates[SECOND_WEEK, "outro-modelo"].reviewed,
        rates[SECOND_WEEK, "outro-modelo"].rate,
    ) == (
        2,
        0.5,
    )


def test_sample_is_varied_and_unreviewed(store: PostgresHistoryStore) -> None:
    reviewed = _cards_of(store, "run-1")[:3]
    for card in reviewed:
        record_review(store, card, "accurate", None)

    sample = sample_cards(store, date(2026, 10, 28), size=4)

    assert len(sample) == 4
    assert {card.id for card in sample}.isdisjoint(reviewed)
    assert all(FIRST_WEEK <= card.content_date <= date(2026, 11, 1) for card in sample)
    assert len({card.area_id for card in sample}) == 4  # uma por área antes de repetir
    assert sample == sample_cards(store, date(2026, 11, 1), size=4)  # estável na mesma semana


def test_commands_record_report_and_sample(
    store: PostgresHistoryStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["history", "sample", "--week", "2026-11-01", "--size", "3", "--json"]) == 0
    sample = json.loads(capsys.readouterr().out)["cards"]
    assert len(sample) == 3

    card = str(sample[0]["id"])
    assert cli.main(["history", "review", card, "--verdict", "inaccurate", "--note", "x"]) == 0
    assert "fake" in capsys.readouterr().out
    assert cli.main(["history", "review", "--report", "--json"]) == 0
    [row] = json.loads(capsys.readouterr().out)["weeks"]
    assert (row["week_start"], row["model"], row["reviewed"], row["inaccurate"]) == (
        "2026-10-26",
        "fake",
        1,
        1,
    )
    assert cli.main(["history", "review", "--report"]) == 0
    assert "fake" in capsys.readouterr().out
    assert cli.main(["history", "review", card]) == 2  # sem --verdict
    assert cli.main(["history", "sample", "--week", "2026-11-01", "--size", "3"]) == 0
