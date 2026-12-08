"""Leitura dos itens e do dia guardados de uma execução (base do reprocessamento e da
republicação). Só leitura."""

import json
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select

from one_percent.domain.models import ContentItem
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.rows import item_from_rows
from one_percent.history.schema import days, item_contents, observations, runs


class StoredRunError(LookupError):
    """A execução não existe ou não tem o que se pediu."""


@dataclass(frozen=True)
class StoredRunItems:
    external_id: str
    content_date: date
    reference_time: datetime
    """O `now` da execução original: as janelas do reprocessamento partem dele."""
    items: tuple[ContentItem, ...]


def load_stored_items(store: PostgresHistoryStore, external_id: str) -> StoredRunItems:
    """Todos os itens que a execução observou, com a data de referência dela.

    A referência é o `generatedAt` do dia gravado; sem dia (execução que falhou), o início da
    execução.
    """
    with store.engine.connect() as connection:
        store.check_schema(connection)
        run = connection.execute(
            select(runs.c.id, runs.c.content_date, runs.c.started_at).where(
                runs.c.external_id == external_id
            )
        ).one_or_none()
        if run is None:
            raise StoredRunError(f"execução {external_id} não encontrada")
        rows = connection.execute(
            select(item_contents, observations.c.popularity, observations.c.coverage)
            .select_from(
                observations.join(item_contents, item_contents.c.id == observations.c.content_id)
            )
            .where(observations.c.run_id == run.id)
            .order_by(observations.c.id)
        ).mappings()
        items = tuple(item_from_rows(dict(row), dict(row)) for row in rows)
        content = connection.scalar(select(days.c.content).where(days.c.run_id == run.id))
    if not items:
        raise StoredRunError(
            f"a execução {external_id} não tem itens guardados (dados brutos vencidos?)"
        )
    reference = run.started_at
    if content is not None:
        reference = datetime.fromisoformat(json.loads(content)["generatedAt"])
    return StoredRunItems(external_id, run.content_date, reference, items)


def load_stored_day(store: PostgresHistoryStore, external_id: str) -> str:
    """O JSON do dia que a execução gravou, como foi gerado."""
    with store.engine.connect() as connection:
        store.check_schema(connection)
        content = connection.scalar(
            select(days.c.content)
            .join(runs, runs.c.id == days.c.run_id)
            .where(runs.c.external_id == external_id)
        )
    if content is None:
        raise StoredRunError(f"a execução {external_id} não gravou nenhum dia")
    return str(content)
