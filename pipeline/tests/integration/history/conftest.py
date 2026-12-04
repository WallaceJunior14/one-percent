import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from one_percent.history.database import create_history_engine
from one_percent.history.migrate import upgrade
from one_percent.history.roles import OWNER, bootstrap_roles
from tests.database_url import read_test_database_url


@dataclass(frozen=True)
class TestDatabase:
    """Banco descartável, criado só para o teste, no servidor indicado por TEST_DATABASE_URL."""

    __test__ = False

    admin_url: str
    name: str


@pytest.fixture(scope="session")
def server_url() -> str:
    url = read_test_database_url(os.environ)
    if url is None:
        pytest.skip("TEST_DATABASE_URL não definida: testes com Postgres pulados")
    return url


@pytest.fixture
def test_database(server_url: str) -> Iterator[TestDatabase]:
    # Cada teste usa um banco novo: nada do que está em TEST_DATABASE_URL é tocado.
    name = f"test_history_{uuid.uuid4().hex[:12]}"
    server = create_history_engine(server_url)
    with server.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text(f'create database "{name}"'))
    url = make_url(server_url).set(database=name).render_as_string(hide_password=False)
    database = TestDatabase(admin_url=url, name=name)
    admin = create_history_engine(url)
    with admin.begin() as connection:
        bootstrap_roles(connection)
    admin.dispose()
    try:
        yield database
    finally:
        with server.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f'drop database "{name}" with (force)'))
        server.dispose()


@pytest.fixture
def migrated_database(test_database: TestDatabase) -> TestDatabase:
    """Banco com o esquema atual, migrado como `history_owner`, como na produção."""
    engine = create_history_engine(test_database.admin_url)
    with engine.connect() as connection:
        connection.execute(text(f"set role {OWNER}"))
        upgrade(connection)
    engine.dispose()
    return test_database


WRITER_PASSWORD = "test-writer-pw-9f3"  # noqa: S105 - senha só do banco descartável de teste


@pytest.fixture
def writer_url(migrated_database: TestDatabase) -> Iterator[str]:
    """Endereço que entra como `history_writer`, como o workflow diário."""
    engine = create_history_engine(migrated_database.admin_url)
    with engine.begin() as connection:
        connection.execute(text(f"alter role history_writer password '{WRITER_PASSWORD}'"))
    yield (
        make_url(migrated_database.admin_url)
        .set(username="history_writer", password=WRITER_PASSWORD)
        .render_as_string(hide_password=False)
    )
    # As funções são do servidor, não do banco descartável: a senha não pode ficar.
    with engine.begin() as connection:
        connection.execute(text("alter role history_writer password null"))
    engine.dispose()
