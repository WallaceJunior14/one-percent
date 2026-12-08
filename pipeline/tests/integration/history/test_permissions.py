from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from one_percent.history.database import create_history_engine
from one_percent.history.roles import READER, WRITER
from tests.integration.history.conftest import TestDatabase

INSERT_RUN = text(
    "insert into runs (external_id, trigger, content_date, pipeline_version) "
    "values (:external_id, 'schedule', '2026-12-03', '0.1.0')"
)


@contextmanager
def _as_role(database: TestDatabase, role: str) -> Iterator[Connection]:
    engine = create_history_engine(database.admin_url)
    with engine.connect() as connection:
        connection.execute(text(f"set role {role}"))
        # Sem o commit, o rollback de um teste negativo desfaria o SET ROLE.
        connection.commit()
        yield connection
    engine.dispose()


def _denied(connection: Connection, statement: str) -> None:
    with pytest.raises(ProgrammingError, match="InsufficientPrivilege"):
        connection.execute(text(statement))
    connection.rollback()


def test_writer_can_read_and_insert_idempotently(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, WRITER) as connection:
        connection.execute(INSERT_RUN, {"external_id": "run-1"})
        upsert = text(f"{INSERT_RUN.text} on conflict do nothing")
        connection.execute(upsert, {"external_id": "run-1"})

        assert connection.scalar(text("select count(*) from runs")) == 1
        assert connection.scalar(text("select count(*) from alembic_version")) == 1


def test_writer_cannot_update_or_delete(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, WRITER) as connection:
        connection.execute(INSERT_RUN, {"external_id": "run-1"})
        connection.commit()

        _denied(connection, "update runs set trigger = 'manual'")
        _denied(connection, "delete from runs")
        _denied(connection, "truncate runs")
        _denied(connection, "drop table runs")
        _denied(connection, "create table intruder (id int)")
        _denied(connection, "insert into alembic_version values ('x')")
        assert connection.scalar(text("select count(*) from runs")) == 1


def test_reader_cannot_insert(migrated_database: TestDatabase) -> None:
    with _as_role(migrated_database, READER) as connection:
        assert connection.scalar(text("select count(*) from runs")) == 0

        _denied(connection, INSERT_RUN.text.replace(":external_id", "'run-1'"))
        _denied(connection, "update runs set trigger = 'manual'")
        _denied(connection, "delete from runs")


def test_only_the_writer_can_record_card_reviews(migrated_database: TestDatabase) -> None:
    # `history review` grava avaliações: precisa da credencial do escritor, sem nova migração.
    admin = create_history_engine(migrated_database.admin_url)
    with admin.begin() as connection:
        connection.execute(text("set role history_owner"))
        connection.execute(INSERT_RUN, {"external_id": "run-1"})
        connection.execute(text("insert into items (card_id, canonical_url) values ('a', 'u')"))
        connection.execute(
            text(
                "insert into days (run_id, content_date, content, content_hash, "
                "schema_version, contract_hash) select id, '2026-12-03', '{}', 'h', '1', 'c' "
                "from runs"
            )
        )
        connection.execute(
            text(
                "insert into published_cards (day_id, item_id, position, card_id, url, title, "
                "summary, area_id, subarea_id, kind) select d.id, i.id, 1, 'a', 'u', 't', 's', "
                "'tech', 'tech.ai', 'news' from days d, items i"
            )
        )
    admin.dispose()
    review = (
        "insert into card_reviews (published_card_id, verdict) "
        "select id, 'accurate' from published_cards"
    )

    with _as_role(migrated_database, READER) as connection:
        _denied(connection, review)
    with _as_role(migrated_database, WRITER) as connection:
        connection.execute(text(review))
        _denied(connection, "update card_reviews set verdict = 'inaccurate'")
        _denied(connection, "delete from card_reviews")


def test_roles_have_no_password_and_no_extra_powers(test_database: TestDatabase) -> None:
    engine = create_history_engine(test_database.admin_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "select rolname, rolpassword is null, rolsuper, rolcreaterole, rolcreatedb "
                r"from pg_authid where rolname like 'history\_%' order by rolname"
            )
        ).all()
    engine.dispose()

    assert [row[0] for row in rows] == ["history_owner", "history_reader", "history_writer"]
    assert all(row[1] is True for row in rows)
    assert not any(row[2] or row[3] or row[4] for row in rows)


def test_tables_created_later_by_owner_get_the_same_grants(migrated_database: TestDatabase) -> None:
    engine = create_history_engine(migrated_database.admin_url)
    with engine.begin() as connection:
        connection.execute(text("set role history_owner"))
        connection.execute(text("create table later (id int)"))
    engine.dispose()

    with _as_role(migrated_database, WRITER) as connection:
        connection.execute(text("insert into later values (1)"))
        _denied(connection, "delete from later")
