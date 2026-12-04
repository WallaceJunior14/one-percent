"""Cria as funções do banco do histórico (ver `roles.sql`)."""

from importlib.resources import files

from sqlalchemy import Connection

OWNER = "history_owner"
WRITER = "history_writer"
READER = "history_reader"


def bootstrap_roles(connection: Connection) -> None:
    script = files("one_percent.history").joinpath("roles.sql").read_text(encoding="utf-8")
    connection.exec_driver_sql(script)
