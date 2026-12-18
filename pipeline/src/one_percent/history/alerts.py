"""Alertas do histórico: cota do banco e fonte que falha em dias seguidos (RNF-202, RF-206).

São avisos, não erros: quem chama imprime e segue, e a execução do dia nunca falha por causa deles.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text

from one_percent.config.settings import HistorySettings
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import failed_sources_by_collected_day

MIB = 1024 * 1024
SOURCE_FAILURE_STREAK = 3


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

    Usa a mesma definição de dia coletado de `history sources` (`queries.py`): repetir o dia não
    soma e ignora execuções puladas, que falharam antes de coletar e reprocessamentos.
    """
    with store.engine.connect() as connection:
        store.check_schema(connection)
        days = failed_sources_by_collected_day(connection, date.min, limit=streak)
    if len(days) < streak:
        return []
    return sorted(set.intersection(*(failed for _, failed in days)))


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
