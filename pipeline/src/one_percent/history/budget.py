"""Custo acumulado do mês e projeção dos dias restantes (spec 003, H3-1 e H3-2).

Soma o custo de todas as execuções do mês, publicadas ou não, repetidas ou reprocessadas.
Execuções com custo desconhecido (nulo) não entram na soma e são contadas à parte.
"""

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Date, bindparam, text

from one_percent.config.settings import BudgetSettings
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.summarizer.anthropic import DAYS_PER_MONTH

_MONTH_TOTALS = text(
    """
    select count(*) as runs,
           count(*) filter (where rr.cost_usd is null) as unknown_cost_runs,
           coalesce(sum(rr.cost_usd), 0) as spent_usd,
           coalesce(sum(rr.input_tokens), 0) as input_tokens,
           coalesce(sum(rr.output_tokens), 0) as output_tokens,
           count(distinct r.content_date) as days_with_runs
    from runs r
    join run_results rr on rr.run_id = r.id
    where r.content_date >= :first and r.content_date < :next_first
    """
).bindparams(bindparam("first", type_=Date), bindparam("next_first", type_=Date))

# Mesma base de `days_with_runs` (execuções terminadas): a execução do dia que só começou ainda
# não conta, e `projected_month_usd` a soma.
_MONTH_DATES = text(
    "select distinct r.content_date from runs r join run_results rr on rr.run_id = r.id "
    "where r.content_date >= :first and r.content_date < :next_first"
).bindparams(bindparam("first", type_=Date), bindparam("next_first", type_=Date))


@dataclass(frozen=True)
class MonthCost:
    month: date
    """Primeiro dia do mês."""
    spent_usd: float
    input_tokens: int
    output_tokens: int
    runs: int
    unknown_cost_runs: int
    days_with_runs: int
    days_remaining: int
    """Dias do mês depois de `today`."""
    budget_usd: float
    projected_usd: float | None
    """Acumulado + média por dia com execução x dias restantes; None com histórico insuficiente."""
    run_dates: frozenset[date] = frozenset()


def _next_month(first: date) -> date:
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


def _days_remaining(first: date, today: date) -> int:
    last_day = calendar.monthrange(first.year, first.month)[1]
    if (today.year, today.month) != (first.year, first.month):
        return last_day if today < first else 0
    return last_day - today.day


def _project(spent: float, days_with_runs: int, days_remaining: int, min_days: int) -> float | None:
    if days_with_runs < min_days:
        return None
    return spent + spent / days_with_runs * days_remaining


def month_cost(
    store: PostgresHistoryStore, month: date, today: date, settings: BudgetSettings
) -> MonthCost:
    first = month.replace(day=1)
    params = {"first": first, "next_first": _next_month(first)}
    with store.engine.connect() as connection:
        store.check_schema(connection)
        totals = connection.execute(_MONTH_TOTALS, params).one()
        run_dates = frozenset(row[0] for row in connection.execute(_MONTH_DATES, params))
    spent = float(totals.spent_usd)
    remaining = _days_remaining(first, today)
    return MonthCost(
        month=first,
        spent_usd=spent,
        input_tokens=int(totals.input_tokens),
        output_tokens=int(totals.output_tokens),
        runs=int(totals.runs),
        unknown_cost_runs=int(totals.unknown_cost_runs),
        days_with_runs=int(totals.days_with_runs),
        days_remaining=remaining,
        budget_usd=settings.monthly_usd,
        projected_usd=_project(
            spent, int(totals.days_with_runs), remaining, settings.projection_min_days
        ),
        run_dates=run_dates,
    )


def projected_month_usd(
    month: MonthCost, current_cost_usd: float, today: date, settings: BudgetSettings
) -> float:
    """Projeção do mês para o alerta, somando a execução que ainda não foi gravada.

    Com histórico suficiente: acumulado + esta execução + média por dia x dias restantes.
    Senão, a regra da spec 002: custo desta execução x 30.
    """
    days = month.days_with_runs + (0 if today in month.run_dates else 1)
    projected = _project(
        month.spent_usd + current_cost_usd,
        days,
        _days_remaining(month.month, today),
        settings.projection_min_days,
    )
    return projected if projected is not None else current_cost_usd * DAYS_PER_MONTH


def month_projection(
    store: PostgresHistoryStore, today: date, settings: BudgetSettings
) -> Callable[[float], float]:
    """Projeção do mês para o alerta de orçamento, dado o custo da execução em andamento."""

    def project(current_cost_usd: float) -> float:
        month = month_cost(store, today, today, settings)
        return projected_month_usd(month, current_cost_usd, today, settings)

    return project
