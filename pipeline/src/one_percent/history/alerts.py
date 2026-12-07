"""Alertas do histórico: cota do banco e fonte que falha em dias seguidos (RNF-202, RF-206).

São avisos, não erros: quem chama imprime e segue, e a execução do dia nunca falha por causa deles.
"""

from dataclasses import dataclass

from sqlalchemy import text

from one_percent.config.settings import HistorySettings
from one_percent.history.postgres import PostgresHistoryStore

MIB = 1024 * 1024
SOURCE_FAILURE_STREAK = 3

_FAILING_SOURCES = text(
    """
    with latest as (
        select distinct on (r.content_date) r.id
        from runs r
        join run_results rr on rr.run_id = r.id
        where rr.status in ('generated', 'not_published')
        order by r.content_date desc, r.started_at desc, r.id desc
        limit :streak
    )
    select sf.source_id
    from latest l
    join source_failures sf on sf.run_id = l.id
    group by sf.source_id
    having count(distinct l.id) = :streak
    order by sf.source_id
    """
)


@dataclass(frozen=True)
class Alert:
    kind: str
    message: str


def quota_alert(size_bytes: int, settings: HistorySettings) -> Alert | None:
    """Avisa quando o banco usa `quota_alert_ratio` ou mais da cota."""
    used_mb = size_bytes / MIB
    if used_mb < settings.quota_mb * settings.quota_alert_ratio:
        return None
    percent = round(100 * used_mb / settings.quota_mb)
    return Alert(
        "quota",
        f"O banco do histórico usa {used_mb:.0f} MB de {settings.quota_mb} MB ({percent}%). "
        "Reduza history.raw_retention_days e rode a limpeza, ou passe ao plano pago.",
    )


def database_size(store: PostgresHistoryStore) -> int:
    with store.engine.connect() as connection:
        return int(connection.scalar(text("select pg_database_size(current_database())")) or 0)


def failing_sources(store: PostgresHistoryStore, streak: int = SOURCE_FAILURE_STREAK) -> list[str]:
    """Fontes que falharam em cada um dos últimos `streak` dias coletados.

    Conta o último registro de cada dia (repetir o dia não soma) e ignora execuções puladas ou
    que falharam antes de coletar.
    """
    with store.engine.connect() as connection:
        store.check_schema(connection)
        rows = connection.execute(_FAILING_SOURCES, {"streak": streak}).all()
    return [row[0] for row in rows]


def collect_alerts(store: PostgresHistoryStore, settings: HistorySettings) -> list[Alert]:
    alerts: list[Alert] = []
    quota = quota_alert(database_size(store), settings)
    if quota:
        alerts.append(quota)
    sources = failing_sources(store)
    if sources:
        alerts.append(
            Alert(
                "source_failures",
                f"Fonte com falha nos últimos {SOURCE_FAILURE_STREAK} dias seguidos: "
                f"{', '.join(sources)}.",
            )
        )
    return alerts


def format_warning(alert: Alert) -> str:
    """Aviso do GitHub Actions; quebras de linha sairiam do aviso."""
    return f"::warning::{' '.join(alert.message.split())}"
