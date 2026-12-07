import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from one_percent import cli
from one_percent.history.database import create_history_engine
from one_percent.history.roles import OWNER, READER, WRITER
from tests.integration.history.conftest import TestDatabase

RAW_TABLES = ("observations", "summaries", "item_contents")
RETENTION_DAYS = 180


@contextmanager
def _as_role(database: TestDatabase, role: str | None) -> Iterator[Connection]:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        if role:
            connection.execute(text(f"set role {role}"))
            connection.commit()
        yield connection
    engine.dispose()


def _seed(connection: Connection, name: str, age_days: int, *, published: bool = False) -> None:
    """Uma execução de `age_days` dias atrás, com um conteúdo, uma observação e um resumo."""
    params = {"name": name, "age": age_days}
    connection.execute(
        text("insert into items (card_id, canonical_url) values (:name, 'https://x/' || :name)"),
        params,
    )
    connection.execute(
        text(
            "insert into runs (external_id, trigger, content_date, pipeline_version, started_at) "
            "values (:name, 'schedule', current_date - :age, '0.1.0', "
            "now() - :age * interval '1 day')"
        ),
        params,
    )
    connection.execute(
        text(
            "insert into item_contents (item_id, content_hash, source_id, source_name, kind, "
            "area_id, subarea_id, title, url, summary, published_at, first_seen_at) "
            "select i.id, :name, 's', 'S', 'news', 'a', 'b', 'T', 'https://x/' || :name, 'R', "
            "now(), now() - :age * interval '1 day' from items i where i.card_id = :name"
        ),
        params,
    )
    connection.execute(
        text(
            "insert into observations (run_id, content_id, decision) "
            "select r.id, c.id, 'card' from runs r, item_contents c "
            "where r.external_id = :name and c.content_hash = :name"
        ),
        params,
    )
    connection.execute(
        text(
            "insert into summaries (run_id, item_id, model, prompt_version) "
            "select r.id, i.id, 'm', 'p' from runs r, items i "
            "where r.external_id = :name and i.card_id = :name"
        ),
        params,
    )
    if published:
        connection.execute(
            text(
                "insert into days (run_id, content_date, content, content_hash, schema_version, "
                "contract_hash) select r.id, r.content_date, '{}', :name, '1', 'h' "
                "from runs r where r.external_id = :name"
            ),
            params,
        )
        connection.execute(
            text(
                "insert into published_cards (day_id, item_id, summary_id, content_id, position, "
                "card_id, url, title, summary, area_id, subarea_id, kind) "
                "select d.id, i.id, s.id, c.id, 1, :name, 'https://x/' || :name, 'T', 'R', 'a', "
                "'b', 'news' from days d, items i, summaries s, item_contents c "
                "where d.content_hash = :name and i.card_id = :name and c.content_hash = :name "
                "and s.item_id = i.id"
            ),
            params,
        )


def _counts(connection: Connection) -> dict[str, int]:
    return {
        table: int(connection.scalar(text(f"select count(*) from {table}")) or 0)  # noqa: S608 - tabelas fixas
        for table in (*RAW_TABLES, "items", "runs", "days", "published_cards")
    }


def _purge(connection: Connection, days: int = RETENTION_DAYS) -> tuple[int, int, int]:
    row = connection.execute(text("select * from purge_expired(:days)"), {"days": days}).one()
    connection.commit()
    return (row[0], row[1], row[2])


def test_deletes_only_expired_raw_data(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, OWNER) as connection:
        _seed(connection, "old", RETENTION_DAYS + 20)
        _seed(connection, "recent", 10)
        connection.commit()

        deleted = _purge(connection)
        counts = _counts(connection)

    assert deleted == (1, 1, 1)
    assert counts["observations"] == counts["summaries"] == counts["item_contents"] == 1
    # Só o dado bruto vence: identidade e execuções permanecem.
    assert counts["items"] == 2
    assert counts["runs"] == 2


def test_keeps_source_of_published_cards(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, OWNER) as connection:
        _seed(connection, "old-published", RETENTION_DAYS + 20, published=True)
        _seed(connection, "old-plain", RETENTION_DAYS + 20)
        connection.commit()

        deleted = _purge(connection)
        remaining = connection.scalar(
            text("select count(*) from item_contents where content_hash = 'old-published'")
        )
        counts = _counts(connection)

    assert deleted == (1, 1, 1)
    assert remaining == 1
    assert counts["observations"] == counts["summaries"] == counts["item_contents"] == 1
    assert counts["published_cards"] == 1


def test_keeps_content_still_referenced_by_a_recent_observation(
    migrated_database: TestDatabase,
) -> None:
    with _as_role(migrated_database, OWNER) as connection:
        _seed(connection, "seen-again", RETENTION_DAYS + 20)
        _seed(connection, "other", 5)
        connection.execute(
            text(
                "insert into observations (run_id, content_id, decision) "
                "select r.id, c.id, 'card' from runs r, item_contents c "
                "where r.external_id = 'other' and c.content_hash = 'seen-again'"
            )
        )
        connection.commit()

        deleted = _purge(connection)

    assert deleted == (1, 1, 0)


def test_rejects_retention_below_30_days(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, OWNER) as connection:
        _seed(connection, "old", 60)
        connection.commit()

        with pytest.raises(DBAPIError, match="30"):
            connection.execute(text("select * from purge_expired(29)"))
        connection.rollback()

        assert _counts(connection)["item_contents"] == 1
        assert _purge(connection, 30) == (1, 1, 1)


@pytest.mark.parametrize("role", [WRITER, READER])
def test_only_the_owner_can_purge(migrated_database: TestDatabase, role: str) -> None:
    with (
        _as_role(migrated_database, role) as connection,
        pytest.raises(DBAPIError, match="InsufficientPrivilege"),
    ):
        connection.execute(text("select * from purge_expired(180)"))


def test_purge_command_uses_the_configured_retention(
    migrated_database: TestDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with _as_role(migrated_database, OWNER) as connection:
        _seed(connection, "old", 200)
        _seed(connection, "recent", 10)
        connection.commit()
    monkeypatch.setenv("HISTORY_DATABASE_URL", migrated_database.admin_url)

    assert cli.main(["history", "purge", "--json"]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report == {
        "retention_days": 180,
        "deleted": {"observations": 1, "summaries": 1, "item_contents": 1},
    }


def test_purge_command_fails_for_the_writer(
    writer_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)

    assert cli.main(["history", "purge"]) == 1

    assert "o comando falhou" in capsys.readouterr().err
