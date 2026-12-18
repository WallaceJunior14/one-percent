"""Custo do mês medido pelo histórico e projeção dos dias restantes (H3-1, H3-2)."""

import json
from datetime import date

import pytest

from one_percent import cli
from one_percent.config.settings import BudgetSettings
from one_percent.history.budget import month_cost, month_projection, projected_month_usd
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import RunOutcome, RunStart, RunStatus

DECEMBER = date(2026, 12, 1)
TODAY = date(2026, 12, 10)
SETTINGS = BudgetSettings(monthly_usd=5, projection_min_days=3)


def _record(
    store: PostgresHistoryStore,
    day: date,
    cost: float | None,
    external_id: str,
    status: RunStatus = "generated",
    tokens: tuple[int, int] = (1000, 200),
) -> None:
    run = RunStart(external_id, "schedule", day, "0.1.0")
    outcome = RunOutcome(
        status=status,
        cost_usd=cost,
        input_tokens=None if cost is None else tokens[0],
        output_tokens=None if cost is None else tokens[1],
    )
    store.finish_run(run, outcome)


def _three_days(store: PostgresHistoryStore) -> None:
    _record(store, date(2026, 12, 1), 0.02, "a")
    _record(store, date(2026, 12, 2), 0.01, "b1", status="failed")
    _record(store, date(2026, 12, 2), 0.03, "b2")  # repetição do mesmo dia
    _record(store, date(2026, 12, 3), 0.02, "c")


def test_sums_failed_and_repeated_runs(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)
    _record(store, date(2026, 11, 30), 9.0, "november")  # outro mês não entra

    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    assert month.spent_usd == pytest.approx(0.08)
    assert month.runs == 4
    assert month.input_tokens == 4000
    assert month.output_tokens == 800
    assert month.budget_usd == 5


def test_projects_remaining_days(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)

    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    # Média de 0,08 / 3 dias com execução, por 21 dias que faltam depois do dia 10.
    assert month.days_with_runs == 3
    assert month.days_remaining == 21
    assert month.projected_usd == pytest.approx(0.08 + 0.08 / 3 * 21)


def test_falls_back_without_enough_history(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _record(store, date(2026, 12, 1), 0.02, "a")

    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    assert month.projected_usd is None
    # Sem projeção do histórico, vale a regra da spec 002: custo de uma execução x 30.
    assert projected_month_usd(month, 0.03, TODAY, SETTINGS) == pytest.approx(0.9)


def test_projection_includes_the_run_still_being_recorded(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)
    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    # O dia de hoje ainda não está no banco: entra como o 4º dia com execução.
    projected = projected_month_usd(month, 0.04, TODAY, SETTINGS)

    assert projected == pytest.approx(0.12 + 0.12 / 4 * 21)


def test_projection_counts_today_once_when_the_run_already_began(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)
    # Ordem real: `begin_run` grava o início antes de o alerta de orçamento rodar (CR-005).
    store.begin_run(RunStart("today", "schedule", TODAY, "0.1.0"))
    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    projected = projected_month_usd(month, 0.04, TODAY, SETTINGS)

    assert projected == pytest.approx(0.12 + 0.12 / 4 * 21)  # hoje é o 4º dia, não o 3º


def test_alert_projection_reads_the_accumulated_month(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    projection = month_projection(store, TODAY, SETTINGS)

    assert projection(0.03) == pytest.approx(0.9)  # sem histórico: regra da spec 002

    _three_days(store)

    assert projection(0.04) == pytest.approx(0.12 + 0.12 / 4 * 21)


def test_counts_runs_with_unknown_cost(writer_url: str) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)
    _record(store, date(2026, 12, 4), None, "unknown", status="failed")

    month = month_cost(store, DECEMBER, TODAY, SETTINGS)

    assert month.unknown_cost_runs == 1
    assert month.spent_usd == pytest.approx(0.08)
    assert month.runs == 5


def test_cost_command_prints_the_month_as_json(
    writer_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = PostgresHistoryStore(writer_url)
    _three_days(store)
    monkeypatch.setenv("HISTORY_DATABASE_URL", writer_url)

    assert (
        cli.main(["history", "cost", "--month", "2026-12", "--today", "2026-12-10", "--json"]) == 0
    )

    printed = json.loads(capsys.readouterr().out)
    assert printed["month"] == "2026-12"
    assert printed["spent_usd"] == pytest.approx(0.08)
    assert printed["projection"] == "history"
    assert printed["unknown_cost_runs"] == 0

    assert cli.main(["history", "cost", "--month", "2026-12", "--today", "2026-12-10"]) == 0
    assert "US$" in capsys.readouterr().out
