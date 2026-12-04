from sqlalchemy import text

from one_percent.history.database import create_history_engine
from tests.integration.history.conftest import TestDatabase


def test_connects_to_test_database(test_database: TestDatabase) -> None:
    engine = create_history_engine(test_database.admin_url)

    with engine.connect() as connection:
        assert connection.scalar(text("select 1")) == 1
        # Produção é Postgres 18; testes com outra versão principal escondem diferenças.
        assert int(connection.scalar(text("show server_version_num")) or 0) // 10_000 == 18
    engine.dispose()


def test_accepts_plain_postgresql_scheme() -> None:
    engine = create_history_engine("postgresql://u:p@127.0.0.1:1/db")

    assert engine.url.drivername == "postgresql+psycopg"
