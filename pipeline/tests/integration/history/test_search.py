"""Busca por texto e filtros no histórico (H7, RF-213)."""

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from one_percent import cli
from one_percent.history.confirm import confirm_hash
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.search import SearchFilters, search_history
from tests.factories import make_item
from tests.fake_sources import FakeSource
from tests.integration.history.conftest import TestDatabase
from tests.integration.history.published import publish_day

DAY = date(2026, 11, 1)


def _stale_source() -> FakeSource:
    """Itens velhos demais para a janela: coletados e descartados (`out_of_window`)."""
    titles = ("Arquivo antigo sobre xilofone", "Arquivo antigo sobre quasar")
    items = [
        make_item(
            kind="news",
            subarea_id="tech.ai",
            hours_ago=24 * 90,
            source_id="stale-source",
            title=title,
        )
        for title in titles
    ]
    return FakeSource("stale-source", items)


def _publish_and_confirm(store: PostgresHistoryStore, out: Path, run: str, days: int = 0) -> bytes:
    published = publish_day(store, out, run, days=days, extra_sources=[_stale_source()])
    assert confirm_hash(store, hashlib.sha256(published).hexdigest()) == "confirmed"
    return published


def _unique_word(title: str) -> str:
    """O último termo do título: não tem outro igual, nem de mesmo radical, nos dados de teste."""
    return title.split()[-1]


def _discarded(store: PostgresHistoryStore) -> dict[str, Any]:
    query = text(
        """
        select ic.title, ic.source_id, o.decision from observations o
        join item_contents ic on ic.id = o.content_id
        where o.decision <> 'card' order by ic.id limit 1
        """
    )
    with store.engine.connect() as connection:
        return dict(connection.execute(query).one()._mapping)


def test_finds_cards_and_collected_items(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = _publish_and_confirm(store, tmp_path, "run-1")
    card = json.loads(published)["cards"][0]
    dropped = _discarded(store)

    [card_hit] = search_history(store, _unique_word(card["title"]))
    [item_hit] = search_history(store, _unique_word(dropped["title"]))

    assert card_hit.origin == "card"
    assert card_hit.content_date == DAY
    assert card_hit.title == card["title"]
    assert card_hit.area_id == card["areaId"]
    assert card_hit.source_id is not None
    assert item_hit.origin == "item"
    assert item_hit.content_date == DAY
    assert item_hit.source_id == dropped["source_id"]
    assert item_hit.decision == dropped["decision"]
    assert search_history(store, "termoqueninguemusou") == []


def test_applies_each_filter(
    migrated_database: TestDatabase, writer_url: str, tmp_path: Path
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = _publish_and_confirm(store, tmp_path / "a", "run-1")
    _publish_and_confirm(store, tmp_path / "b", "run-2", days=1)
    card = json.loads(published)["cards"][0]
    dropped = _discarded(store)
    everything = search_history(store, None, limit=10_000)
    assert {hit.origin for hit in everything} == {"card", "item"}
    assert {hit.content_date for hit in everything} == {DAY, DAY + timedelta(days=1)}

    def run(**filters: Any) -> list[Any]:
        hits = search_history(store, None, SearchFilters(**filters), limit=10_000)
        assert hits, filters
        return hits

    assert {h.content_date for h in run(until=DAY)} == {DAY}
    assert {h.content_date for h in run(since=DAY + timedelta(days=1))} == {DAY + timedelta(days=1)}
    assert {h.area_id for h in run(area=card["areaId"])} == {card["areaId"]}
    assert {h.subarea_id for h in run(subarea=card["subareaId"])} == {card["subareaId"]}
    assert {h.source_id for h in run(source=dropped["source_id"])} == {dropped["source_id"]}
    assert {h.item_type for h in run(item_type="paper")} == {"paper"}
    assert {h.origin for h in run(decision="card")} == {"card"}
    assert {h.decision for h in run(decision=dropped["decision"])} == {dropped["decision"]}
    assert {h.origin for h in run(status="published")} == {"card"}
    assert {h.origin for h in run(status="discarded")} == {"item"}
    word = _unique_word(card["title"])
    assert search_history(store, word, SearchFilters(area="outra-area")) == []
    assert len(search_history(store, None, limit=3)) == 3


def test_search_command_prints_json(
    migrated_database: TestDatabase,
    writer_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = PostgresHistoryStore(writer_url)
    published = _publish_and_confirm(store, tmp_path, "run-1")
    word = _unique_word(json.loads(published)["cards"][0]["title"])
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)

    assert cli.main(["history", "search", word, "--status", "published", "--json"]) == 0

    [hit] = json.loads(capsys.readouterr().out)["results"]
    assert hit["origin"] == "card"
    assert hit["content_date"] == "2026-11-01"

    assert cli.main(["history", "search", word]) == 0
    assert "2026-11-01" in capsys.readouterr().out
