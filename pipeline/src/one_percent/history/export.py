"""Exportação do histórico em JSON Lines: uma linha por registro, um arquivo por tabela (RF-214).

Formato aberto, que não depende do banco. As tabelas não guardam segredos; o `pg_dump` do
workflow de backup continua sendo a cópia fiel para restaurar.
"""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

from sqlalchemy import Table

from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.schema import metadata

BATCH_SIZE = 1000


def table_names() -> list[str]:
    return [table.name for table in metadata.sorted_tables]


def _default(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)  # texto: um float perderia precisão do custo
    raise TypeError(f"valor sem representação em JSON: {type(value).__name__}")


def export_table(store: PostgresHistoryStore, table: Table, stream: TextIO) -> int:
    """Escreve a tabela em `stream`, ordenada pela chave primária; devolve quantos registros."""
    query = table.select().order_by(*table.primary_key.columns)
    count = 0
    with store.engine.connect() as connection:
        store.check_schema(connection)
        result = connection.execution_options(stream_results=True, yield_per=BATCH_SIZE).execute(
            query
        )
        for row in result.mappings():
            stream.write(json.dumps(dict(row), default=_default, ensure_ascii=False))
            stream.write("\n")
            count += 1
    return count


def export_all(store: PostgresHistoryStore, directory: Path) -> dict[str, int]:
    """Um arquivo `<tabela>.jsonl` por tabela em `directory`; devolve os registros por tabela."""
    directory.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for table in metadata.sorted_tables:
        with (directory / f"{table.name}.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            counts[table.name] = export_table(store, table, file)
    return counts
