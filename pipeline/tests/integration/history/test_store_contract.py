"""A mesma bateria vale para a versão em memória e para o Postgres (RNF-211)."""

from datetime import date

import pytest

from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import RunOutcome, RunStart
from one_percent.history.store import HistoryStore, InMemoryHistoryStore, NullHistoryStore


def _run(external_id: str = "run-1") -> RunStart:
    return RunStart(
        external_id=external_id,
        trigger="schedule",
        content_date=date(2026, 11, 1),
        pipeline_version="0.1.0",
        params={"fake": False},
    )


@pytest.fixture(params=["memory", "postgres"])
def store(request: pytest.FixtureRequest) -> HistoryStore:
    if request.param == "memory":
        return InMemoryHistoryStore()
    return PostgresHistoryStore(request.getfixturevalue("writer_url"))


def test_starting_same_run_twice_creates_one_run(store: HistoryStore) -> None:
    store.begin_run(_run())
    store.begin_run(_run())

    assert [run.external_id for run in store.list_runs()] == ["run-1"]


def test_run_without_result_is_reported_as_interrupted(store: HistoryStore) -> None:
    store.begin_run(_run("interrupted"))
    store.begin_run(_run("done"))
    store.finish_run(_run("done"), RunOutcome(status="skipped", reason="already_published"))

    status = {run.external_id: run.status for run in store.list_runs()}

    assert status == {"interrupted": "interrupted", "done": "skipped"}


def test_finishing_without_a_recorded_start_creates_the_run(store: HistoryStore) -> None:
    store.finish_run(_run(), RunOutcome(status="failed", reason="invalid_settings"))

    [stored] = store.list_runs()
    assert (stored.external_id, stored.status, stored.reason) == (
        "run-1",
        "failed",
        "invalid_settings",
    )


def test_finishing_twice_keeps_the_first_result(store: HistoryStore) -> None:
    store.begin_run(_run())
    store.finish_run(_run(), RunOutcome(status="not_published", reason="below_minimum"))
    store.finish_run(_run(), RunOutcome(status="generated"))

    [stored] = store.list_runs()
    assert stored.status == "not_published"


def test_null_store_records_nothing() -> None:
    store = NullHistoryStore()

    store.begin_run(_run())
    store.finish_run(_run(), RunOutcome(status="generated"))

    assert store.list_runs() == ()
