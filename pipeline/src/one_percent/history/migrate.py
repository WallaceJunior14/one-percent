"""Executa as migrações do histórico (Alembic) numa conexão já aberta."""

from importlib.resources import files

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection

HEAD = "head"
BASE = "base"


def _config(connection: Connection | None) -> Config:
    config = Config()
    config.set_main_option(
        "script_location", str(files("one_percent.history").joinpath("migrations"))
    )
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def upgrade(connection: Connection, revision: str = HEAD) -> None:
    command.upgrade(_config(connection), revision)
    connection.commit()


def downgrade(connection: Connection, revision: str = BASE) -> None:
    command.downgrade(_config(connection), revision)
    connection.commit()


def expected_revision() -> str:
    """A revisão mais recente que este código conhece."""
    script = ScriptDirectory.from_config(_config(None))
    head = script.get_current_head()
    if head is None:
        raise RuntimeError("nenhuma migração encontrada")
    return head
