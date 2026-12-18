"""Nenhuma falha do histórico impede a publicação nem vaza segredos (RNF-204, 205, 207)."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import text

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.history.database import create_history_engine
from one_percent.history.guard import GuardedHistoryStore
from one_percent.history.migrate import upgrade
from one_percent.history.postgres import PostgresHistoryStore, StoreTimeouts
from one_percent.history.records import RunOutcome, RunStart, StoredRun
from one_percent.history.roles import OWNER
from one_percent.history.store import HistoryStore, InMemoryHistoryStore
from one_percent.pipeline import run_pipeline
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW
from tests.fake_sources import sources_covering_all_areas
from tests.integration.history.conftest import TestDatabase

CONFIG = load_config()
RUN = RunStart("run-1", "schedule", NOW.date(), "0.1.0")
PASSWORD = "S3cr3t-Canary-7781"  # noqa: S105 - senha reconhecível para procurar vazamentos
USER = "canary_user"
# Nome que não resolve: o psycopg falha na hora e, de verdade, cita o host na mensagem de erro.
# (Uma porta fechada em 127.0.0.1 faz o Windows esperar 2 s por tentativa.)
DEAD_URL = f"postgresql://{USER}:{PASSWORD}@host.invalid:5432/canary_db"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds


QUICK = StoreTimeouts(connect_seconds=1, total_seconds=60)


def _guard(
    make_store: Callable[[StoreTimeouts], HistoryStore],
    clock: FakeClock | None = None,
    alerts: list[str] | None = None,
    timeouts: StoreTimeouts | None = None,
) -> GuardedHistoryStore:
    clock = clock or FakeClock()
    return GuardedHistoryStore(
        make_store,
        clock=lambda: clock.now,
        sleep=clock.sleep,
        alert=(alerts if alerts is not None else []).append,
        timeouts=timeouts,
    )


def _publish(store: HistoryStore, out: Path) -> bool:
    return run_pipeline(
        CONFIG,
        PipelineSettings(),
        sources_covering_all_areas(CONFIG),
        FakeSummarizer(),
        NOW,
        out,
        history=store,
        run=RUN,
    ).published


def test_publishes_when_database_is_down(tmp_path: Path) -> None:
    alerts: list[str] = []
    store = _guard(
        lambda timeouts: PostgresHistoryStore(DEAD_URL, timeouts), alerts=alerts, timeouts=QUICK
    )

    assert _publish(store, tmp_path)

    assert (tmp_path / "latest.json").exists()
    assert alerts


def test_publishes_when_database_is_slow(tmp_path: Path) -> None:
    clock = FakeClock()
    calls: list[StoreTimeouts] = []

    class SlowStore:
        def __init__(self, timeouts: StoreTimeouts) -> None:
            calls.append(timeouts)
            self._limit = timeouts.total_seconds

        def begin_run(self, *args: object) -> None:
            clock.now += min(50, self._limit)  # o banco corta a consulta no limite pedido
            raise TimeoutError

        finish_run = begin_run
        published_since = begin_run

        def list_runs(self) -> tuple[StoredRun, ...]:
            return ()

    alerts: list[str] = []
    store = _guard(SlowStore, clock, alerts)

    assert _publish(store, tmp_path)

    # begin_run, a leitura dos dias anteriores e finish_run: no máximo 60 s cada um, somando as
    # tentativas.
    assert clock.now <= 3 * 60 + 3 * 2
    assert all(t.total_seconds <= 60 and t.connect_seconds <= 10 for t in calls)
    assert len(calls) <= 9
    assert alerts


def test_stops_after_three_attempts() -> None:
    clock = FakeClock()
    calls: list[int] = []

    class Failing:
        def __init__(self, timeouts: StoreTimeouts) -> None:
            calls.append(1)

        def begin_run(self, run: RunStart) -> None:
            raise ConnectionError

    _guard(Failing, clock).begin_run(RUN)  # type: ignore[arg-type]

    assert len(calls) == 3


def test_publishes_when_schema_is_outdated(test_database: TestDatabase, tmp_path: Path) -> None:
    engine = create_history_engine(test_database.admin_url)
    with engine.connect() as connection:
        connection.execute(text(f"set role {OWNER}"))
        upgrade(connection, "0001")
    engine.dispose()
    alerts: list[str] = []
    store = _guard(
        lambda timeouts: PostgresHistoryStore(test_database.admin_url, timeouts), alerts=alerts
    )

    assert _publish(store, tmp_path)

    assert any("esquema" in alert for alert in alerts)
    engine = create_history_engine(test_database.admin_url)
    with engine.connect() as connection:
        assert connection.scalar(text("select count(*) from runs")) == 0
    engine.dispose()


def test_never_exposes_secrets(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    alerts: list[str] = []
    store = _guard(
        lambda timeouts: PostgresHistoryStore(DEAD_URL, timeouts), alerts=alerts, timeouts=QUICK
    )

    with caplog.at_level("DEBUG"):
        store.begin_run(RUN)
        store.finish_run(RUN, RunOutcome(status="skipped"))

    everything = caplog.text + capsys.readouterr().out + capsys.readouterr().err + "".join(alerts)
    assert alerts
    for secret in (PASSWORD, USER, "canary_db", "host.invalid"):
        assert secret not in everything
    assert all(PASSWORD not in repr(record.__dict__) for record in caplog.records)


def test_timeout_arguments_follow_the_plan() -> None:
    assert (StoreTimeouts().connect_seconds, StoreTimeouts().total_seconds) == (10, 60)


class _FailsToBegin(InMemoryHistoryStore):
    def begin_run(self, run: RunStart) -> None:
        raise OSError("banco fora do ar")


def test_start_failure_alert_reaches_the_recorded_outcome() -> None:
    inner = InMemoryHistoryStore()
    alerts: list[str] = []
    calls = {"n": 0}

    def make(timeouts: StoreTimeouts) -> HistoryStore:
        calls["n"] += 1
        return _FailsToBegin() if calls["n"] <= 3 else inner  # begin_run esgota as 3 tentativas

    store = _guard(make, alerts=alerts)
    store.begin_run(RUN)

    store.finish_run(RUN, RunOutcome(status="generated", cost_usd=0.0))

    outcome = inner.outcome(RUN.external_id)
    assert outcome is not None
    assert len(alerts) == 1
    assert any("início da execução" in a for a in outcome.alerts)


def test_a_hung_operation_is_cut_at_the_total_deadline(tmp_path: Path) -> None:
    release = threading.Event()
    alerts: list[str] = []

    class Hung:
        def __init__(self, timeouts: StoreTimeouts) -> None:
            pass

        def begin_run(self, run: RunStart) -> None:
            release.wait(30)  # servidor que aceitou a conexão e não responde mais

    store = GuardedHistoryStore(
        Hung,  # type: ignore[arg-type]
        timeouts=StoreTimeouts(connect_seconds=0.2, total_seconds=0.3),
        sleep=lambda seconds: None,
        alert=alerts.append,
    )
    started = time.monotonic()
    try:
        store.begin_run(RUN)
    finally:
        release.set()

    assert time.monotonic() - started < 10  # o prazo vale para a operação, não só por comando
    assert alerts and "TimeoutError" in alerts[0]
