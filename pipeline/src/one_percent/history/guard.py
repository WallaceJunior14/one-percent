"""Isola o pipeline das falhas do histórico (RNF-207).

Cada operação tem até 3 tentativas e 60 s no total, somando as esperas. Se falhar, sai um alerta
e o dia é publicado normalmente. Nada do erro original é registrado além do tipo: mensagens do
driver podem trazer host, usuário ou trechos do endereço do banco (RNF-205).
"""

import logging
import os
import time
from collections.abc import Callable
from datetime import date
from typing import TypeVar

from one_percent.domain.published import PublishedRef
from one_percent.history.postgres import HistorySchemaError, StoreTimeouts
from one_percent.history.records import RunOutcome, RunStart, StoredRun
from one_percent.history.store import HistoryStore

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
T = TypeVar("T")


def emit_alert(message: str) -> None:
    logger.warning(message)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Só esta linha vira anotação no resumo da execução.
        print(f"::warning::{message}", flush=True)


class GuardedHistoryStore:
    def __init__(
        self,
        make_store: Callable[[StoreTimeouts], HistoryStore],
        *,
        timeouts: StoreTimeouts | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        alert: Callable[[str], None] = emit_alert,
    ) -> None:
        self._make_store = make_store
        self._timeouts = timeouts or StoreTimeouts()
        self._clock = clock
        self._sleep = sleep
        self._alert = alert

    def begin_run(self, run: RunStart) -> None:
        self._guarded("início da execução", lambda store: store.begin_run(run), None)

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        self._guarded("resultado da execução", lambda store: store.finish_run(run, outcome), None)

    def list_runs(self) -> tuple[StoredRun, ...]:
        return self._guarded("consulta", lambda store: store.list_runs(), ())

    def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...] | None:
        return self._guarded(
            "comparação com dias anteriores", lambda store: store.published_since(first, last), None
        )

    def _guarded(self, what: str, operation: Callable[[HistoryStore], T], fallback: T) -> T:
        started = self._clock()
        last: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            remaining = self._timeouts.total_seconds - (self._clock() - started)
            if remaining <= 0:
                break
            timeouts = StoreTimeouts(min(self._timeouts.connect_seconds, remaining), remaining)
            try:
                return operation(self._make_store(timeouts))
            except Exception as error:
                last = error
                logger.info("histórico: tentativa %d de %d falhou (%s)",
                            attempt, MAX_ATTEMPTS, type(error).__name__)  # fmt: skip
                if attempt < MAX_ATTEMPTS:
                    self._sleep(min(RETRY_DELAY_SECONDS, max(0.0, remaining - 1)))
        self._alert(f"histórico indisponível, o dia segue sem ele ({what}): {_describe(last)}")
        return fallback


def _describe(error: Exception | None) -> str:
    if error is None:
        return "tempo esgotado"
    if isinstance(error, HistorySchemaError):
        return f"esquema desatualizado ({error})"
    return type(error).__name__
