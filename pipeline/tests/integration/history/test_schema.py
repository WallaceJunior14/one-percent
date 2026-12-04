import pytest
from sqlalchemy import Connection, inspect, text
from sqlalchemy.exc import IntegrityError

from one_percent.history.database import create_history_engine
from tests.integration.history.conftest import TestDatabase


@pytest.fixture
def connection(migrated_database: TestDatabase) -> Connection:
    engine = create_history_engine(migrated_database.admin_url)
    with engine.connect() as connection:
        yield connection  # type: ignore[misc]
    engine.dispose()


def _seed_day(connection: Connection) -> int:
    connection.execute(
        text(
            "insert into runs (external_id, trigger, content_date, pipeline_version) "
            "values ('r1', 'import', '2026-11-01', '0.1.0')"
        )
    )
    day_id = connection.scalar(
        text(
            "insert into days (run_id, content_date, content, content_hash, schema_version, "
            "contract_hash) select id, '2026-11-01', '{}', 'h', '1', 'c' from runs returning id"
        )
    )
    connection.execute(text("insert into items (card_id, canonical_url) values ('c_1', 'u')"))
    return int(day_id or 0)


PUBLISHED_CARD = (
    "insert into published_cards (day_id, item_id, position, card_id, url, title, summary, "
    "area_id, subarea_id, kind) select :day, id, 1, 'c_1', 'https://x.test/1', 'Título', "
    "'Resumo em português', 'tech', 'tech.ai', :kind from items"
)


def test_published_card_accepts_imported_day_without_summary_or_content(
    connection: Connection,
) -> None:
    day_id = _seed_day(connection)

    connection.execute(text(PUBLISHED_CARD), {"day": day_id, "kind": "news"})

    row = connection.execute(
        text("select summary_id, content_id, original_title from published_cards")
    ).one()
    assert tuple(row) == (None, None, None)


def test_published_cards_can_be_searched_in_portuguese(connection: Connection) -> None:
    day_id = _seed_day(connection)
    connection.execute(text(PUBLISHED_CARD), {"day": day_id, "kind": "news"})

    # Em `portuguese`, "resumos" e "resumo" têm o mesmo radical.
    found = connection.scalar(
        text(
            "select count(*) from published_cards "
            "where to_tsvector('portuguese', title || ' ' || summary) "
            "@@ plainto_tsquery('portuguese', 'resumos')"
        )
    )

    assert found == 1


def test_published_card_rejects_unknown_kind(connection: Connection) -> None:
    day_id = _seed_day(connection)

    with pytest.raises(IntegrityError):
        connection.execute(text(PUBLISHED_CARD), {"day": day_id, "kind": "video"})


@pytest.mark.parametrize(
    ("verdict", "valid"), [("accurate", True), ("inaccurate", True), ("good", False)]
)
def test_review_verdict_is_accurate_or_inaccurate(
    connection: Connection, verdict: str, valid: bool
) -> None:
    day_id = _seed_day(connection)
    connection.execute(text(PUBLISHED_CARD), {"day": day_id, "kind": "news"})
    insert = text(
        "insert into card_reviews (published_card_id, verdict) "
        "select id, :verdict from published_cards"
    )

    if valid:
        connection.execute(insert, {"verdict": verdict})
    else:
        with pytest.raises(IntegrityError):
            connection.execute(insert, {"verdict": verdict})


def test_run_results_keep_counts_per_stage(connection: Connection) -> None:
    columns = {column["name"] for column in inspect(connection).get_columns("run_results")}

    assert {
        "collected_count",
        "in_window_count",
        "unique_count",
        "selected_count",
        "summarized_count",
        "card_count",
        "shortened_count",
        "compared_with_history",
    } <= columns


def test_foreign_keys_used_by_retention_are_indexed(connection: Connection) -> None:
    inspector = inspect(connection)
    indexed = {
        (table, column)
        for table in inspector.get_table_names()
        for index in inspector.get_indexes(table)
        for column in index["column_names"][:1]
    }

    for table, column in [
        ("observations", "related_content_id"),
        ("published_cards", "summary_id"),
        ("published_cards", "content_id"),
        ("published_cards", "card_id"),
        ("published_cards", "url"),
    ]:
        assert (table, column) in indexed


def test_search_vectors_are_not_stored(connection: Connection) -> None:
    # O vetor guardado ocupava 78% do espaço dos itens, e o plano gratuito tem 1 GB.
    stored = connection.execute(
        text(
            "select table_name from information_schema.columns "
            "where udt_name = 'tsvector' and table_schema = current_schema()"
        )
    ).all()
    assert stored == []
