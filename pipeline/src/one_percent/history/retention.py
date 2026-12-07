"""Retenção dos dados brutos: chama `purge_expired`, que roda no banco (RNF-208, RNF-210)."""

from dataclasses import dataclass

from sqlalchemy import text

from one_percent.history.postgres import PostgresHistoryStore


@dataclass(frozen=True)
class PurgeReport:
    observations: int
    summaries: int
    item_contents: int


def purge_expired(store: PostgresHistoryStore, retention_days: int) -> PurgeReport:
    """Apaga o dado bruto vencido que nenhum card publicado usa.

    Só o dono do banco pode executar a função; o banco recusa prazos menores que 30 dias.
    """
    with store.engine.begin() as connection:
        store.check_schema(connection)
        row = connection.execute(
            text("select * from purge_expired(:days)"), {"days": retention_days}
        ).one()
    return PurgeReport(observations=row[0], summaries=row[1], item_contents=row[2])
