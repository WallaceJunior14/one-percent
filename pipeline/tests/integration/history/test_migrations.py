from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text

from one_percent.history.database import create_history_engine
from one_percent.history.migrate import downgrade, upgrade
from one_percent.history.roles import OWNER
from one_percent.history.schema import metadata
from tests.integration.history.conftest import TestDatabase


def _owner_connection(database: TestDatabase) -> Connection:
    """Conexão que migra como `history_owner`, como a produção, e não como superusuário."""
    connection = create_history_engine(database.admin_url).connect()
    connection.execute(text(f"set role {OWNER}"))
    return connection


def _tables(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names()) - {"alembic_version"}


def test_upgrades_downgrades_and_upgrades_again(test_database: TestDatabase) -> None:
    with _owner_connection(test_database) as connection:
        upgrade(connection)
        assert _tables(connection) == set(metadata.tables)

        downgrade(connection)
        assert _tables(connection) == set()

        upgrade(connection)
        assert _tables(connection) == set(metadata.tables)


def test_schema_matches_migrations(test_database: TestDatabase) -> None:
    with _owner_connection(test_database) as connection:
        upgrade(connection)
        diff = compare_metadata(MigrationContext.configure(connection), metadata)

    assert diff == []
