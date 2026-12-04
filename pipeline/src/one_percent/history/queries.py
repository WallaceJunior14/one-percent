"""Consultas do mantenedor ao histórico (só leitura)."""

from datetime import date

from sqlalchemy import select

from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.schema import days, publications


def published_day(store: PostgresHistoryStore, content_date: date) -> str | None:
    """O JSON do dia exatamente como foi publicado; None se nenhuma versão foi confirmada.

    Com mais de uma versão, vale a confirmada mais recente.
    """
    query = (
        select(days.c.content)
        .join(publications, publications.c.day_id == days.c.id)
        .where(days.c.content_date == content_date)
        .order_by(publications.c.confirmed_at.desc(), days.c.id.desc())
        .limit(1)
    )
    with store.engine.connect() as connection:
        store.check_schema(connection)
        return connection.scalar(query)
