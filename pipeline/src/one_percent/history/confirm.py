"""Confirma que um dia gravado chegou ao site público, pelo hash do conteúdo (H1-7, RF-205).

Não depende de quem publicou: basta o `latest.json` do site ter os mesmos bytes do dia gravado.
Só precisa de SELECT e INSERT (`history_writer`) e pode ser repetido sem efeito.
"""

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.schema import days, publications, run_results, runs

logger = logging.getLogger(__name__)

ConfirmStatus = Literal["confirmed", "already_confirmed", "unknown"]
LatestStatus = Literal["confirmed", "already_confirmed", "unknown", "timeout", "unavailable"]

WAIT_SECONDS = 300
POLL_SECONDS = 15
PENDING_WINDOW = timedelta(hours=3)
"""Só um dia gravado há pouco justifica esperar o site: um dia antigo que nunca chegou ao Pages
(falha na publicação) não pode atrasar todas as execuções seguintes."""


def content_digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def confirm_hash(store: PostgresHistoryStore, digest: str) -> ConfirmStatus:
    """Marca como publicado o dia com este hash. Com mais de um, vale o mais antigo."""
    with store.engine.begin() as connection:
        store.check_schema(connection)
        rows = connection.execute(
            select(days.c.id, publications.c.day_id)
            .select_from(days.outerjoin(publications, publications.c.day_id == days.c.id))
            .where(days.c.content_hash == digest)
            .order_by(days.c.id)
        ).all()
        if not rows:
            return "unknown"
        if any(row[1] is not None for row in rows):
            return "already_confirmed"
        connection.execute(
            pg_insert(publications)
            .values(day_id=rows[0][0], confirmed_hash=digest)
            .on_conflict_do_nothing(index_elements=["day_id"])
        )
        return "confirmed"


def has_pending_days(store: PostgresHistoryStore, window: timedelta = PENDING_WINDOW) -> bool:
    """Há um dia gerado há pouco que ainda não foi confirmado?

    Só execuções `generated` contam: `not_published` grava o dia, mas nunca o envia ao site.
    """
    query = select(
        exists()
        .where(days.c.run_id == runs.c.id)
        .where(run_results.c.run_id == runs.c.id)
        .where(run_results.c.status == "generated")
        .where(~exists().where(publications.c.day_id == days.c.id))
        .where(runs.c.started_at > func.now() - window)
    )
    with store.engine.connect() as connection:
        store.check_schema(connection)
        return bool(connection.scalar(query))


@dataclass(frozen=True)
class Waiting:
    timeout_seconds: float = WAIT_SECONDS
    interval_seconds: float = POLL_SECONDS
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def confirm_latest(
    store: PostgresHistoryStore,
    fetch_latest: Callable[[], bytes | None],
    waiting: Waiting | None = None,
) -> LatestStatus:
    """Confirma o dia que o site serve agora, esperando a atualização do Pages se preciso.

    `fetch_latest` devolve os bytes do `latest.json` público, ou None se não conseguiu lê-los.
    Só espera quando há um dia recente ainda não confirmado; senão confere uma vez e encerra.
    """
    waiting = waiting or Waiting()
    started = waiting.clock()
    wait = has_pending_days(store)
    status: LatestStatus = "unavailable"
    while True:
        content = fetch_latest()
        if content is not None:
            found = confirm_hash(store, content_digest(content))
            # Com um dia pendente, um hash já confirmado é o dia anterior ainda servido pelo
            # Pages: continua esperando em vez de dar o dia de hoje por tratado.
            if found == "confirmed" or (found == "already_confirmed" and not wait):
                return found
            status = "unknown"
        if not wait:
            return status
        if waiting.clock() - started + waiting.interval_seconds > waiting.timeout_seconds:
            return "timeout"
        logger.info("o site ainda não serve o dia gravado; nova conferência em %.0f s",
                    waiting.interval_seconds)  # fmt: skip
        waiting.sleep(waiting.interval_seconds)
