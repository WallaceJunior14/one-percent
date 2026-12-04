from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, insert, select

from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem
from one_percent.domain.normalize import canonical_url
from one_percent.history.database import create_history_engine
from one_percent.history.rows import content_values, item_from_rows, observation_values
from one_percent.history.schema import item_contents, items, observations, runs
from tests.factories import make_item
from tests.integration.history.conftest import TestDatabase


@pytest.fixture
def connection(migrated_database: TestDatabase) -> Iterator[Connection]:
    engine = create_history_engine(migrated_database.admin_url)
    with engine.begin() as connection:
        yield connection
    engine.dispose()


def _store(connection: Connection, item: ContentItem) -> None:
    run_id = connection.execute(
        insert(runs)
        .values(external_id="r", trigger="manual", content_date="2026-11-01", pipeline_version="x")
        .returning(runs.c.id)
    ).scalar_one()
    item_id = connection.execute(
        insert(items)
        .values(card_id=card_id(item), canonical_url=canonical_url(item.url))
        .returning(items.c.id)
    ).scalar_one()
    content_id = connection.execute(
        insert(item_contents).values(content_values(item, item_id)).returning(item_contents.c.id)
    ).scalar_one()
    connection.execute(
        insert(observations).values(observation_values(item, run_id, content_id, "card"))
    )


@pytest.mark.parametrize(
    "item",
    [
        make_item(popularity=12, source_weight=1.7, coverage=3),
        make_item(
            kind="paper",
            authors=("Ana", "Beto", "Cris", "Dani"),
            venue="arXiv",
            is_preprint=True,
            pdf_url="https://example.com/a.pdf",
            popularity=5,
            url="https://Example.com/Item-1?utm_source=x",
        ),
    ],
)
def test_content_item_survives_a_round_trip(connection: Connection, item: ContentItem) -> None:
    _store(connection, item)

    content = connection.execute(select(item_contents)).mappings().one()
    observation = connection.execute(select(observations)).mappings().one()

    assert item_from_rows(content, observation) == item
