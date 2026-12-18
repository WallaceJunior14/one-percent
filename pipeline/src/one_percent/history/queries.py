"""Consultas do mantenedor ao histórico (só leitura)."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import ARRAY, BigInteger, Connection, Date, Integer, bindparam, select, text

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
        content: str | None = connection.scalar(query)
        return content


@dataclass(frozen=True)
class FailureRecord:
    external_id: str
    content_date: date
    reason: str
    attempts: int


@dataclass(frozen=True)
class SourceHealth:
    source_id: str
    consecutive_days: int
    """Dias seguidos, até o último dia coletado, em que a fonte falhou; 0 se esse dia deu certo."""
    total_failures: int
    failures: tuple[FailureRecord, ...]
    """Do mais recente ao mais antigo."""


_FAILURES = text(
    """
    select sf.source_id, r.external_id, r.content_date, sf.reason, sf.attempts
    from source_failures sf
    join runs r on r.id = sf.run_id
    where r.content_date >= :since
    order by r.content_date desc, r.started_at desc, r.id desc, sf.id desc
    """
).bindparams(bindparam("since", type_=Date))

_COLLECTED_DAYS = text(
    """
    select distinct on (r.content_date) r.content_date, r.id
    from runs r
    join run_results rr on rr.run_id = r.id
    where rr.status in ('generated', 'not_published') and r.content_date >= :since
      and r.origin_run_id is null
    order by r.content_date desc, r.started_at desc, r.id desc
    limit :limit
    """
).bindparams(bindparam("since", type_=Date), bindparam("limit", type_=Integer))

_FAILED_BY_RUN = text(
    "select run_id, source_id from source_failures where run_id = any(:run_ids)"
).bindparams(bindparam("run_ids", type_=ARRAY(BigInteger)))


def failed_sources_by_collected_day(
    connection: Connection, since: date, limit: int | None = None
) -> list[tuple[int, set[str]]]:
    """Uma entrada por dia coletado, do mais recente ao mais antigo: o id da execução que o
    descreve e as fontes que falharam nela.

    É a única definição de "último registro de cada dia coletado": repetir o dia não soma e
    execuções puladas, que falharam antes de coletar ou reprocessamentos ficam de fora.
    """
    collected = connection.execute(_COLLECTED_DAYS, {"since": since, "limit": limit}).all()
    failed_by_run: dict[int, set[str]] = defaultdict(set)
    if collected:
        rows = connection.execute(_FAILED_BY_RUN, {"run_ids": [row.id for row in collected]})
        for row in rows:
            failed_by_run[row.run_id].add(row.source_id)
    return [(row.id, failed_by_run[row.id]) for row in collected]


def source_health(store: PostgresHistoryStore, since: date) -> list[SourceHealth]:
    """Falhas por fonte desde `since`: em quais execuções, por quê e há quantos dias seguidos.

    A sequência conta o último registro de cada dia coletado (repetir o dia não soma) e ignora
    execuções puladas, que falharam antes de coletar ou que são reprocessamentos (não coletam).
    """
    with store.engine.connect() as connection:
        store.check_schema(connection)
        failures = connection.execute(_FAILURES, {"since": since}).all()
        collected = failed_sources_by_collected_day(connection, since)
    records: dict[str, list[FailureRecord]] = defaultdict(list)
    for row in failures:
        records[row.source_id].append(
            FailureRecord(row.external_id, row.content_date, row.reason, row.attempts)
        )
    return [
        SourceHealth(
            source_id,
            _streak(source_id, [failed for _, failed in collected]),
            len(entries),
            tuple(entries),
        )
        for source_id, entries in sorted(records.items())
    ]


def _streak(source_id: str, failed_per_day: list[set[str]]) -> int:
    """`failed_per_day` vem do dia mais recente ao mais antigo."""
    count = 0
    for failed in failed_per_day:
        if source_id not in failed:
            break
        count += 1
    return count


@dataclass(frozen=True)
class DayOperation:
    content_date: date
    external_id: str
    status: str
    reason: str | None
    runs: int
    """Quantas execuções o dia teve; o resumo é da última que não foi pulada."""
    collected_by_source: dict[str, int]
    discarded_by_reason: dict[str, int]
    cards_by_area: dict[str, int]
    shortened: int
    alerts: tuple[str, ...]
    cost_usd: float | None


_DAY_RUNS = text(
    """
    select distinct on (r.content_date)
        r.content_date, r.id, r.external_id, rr.status, rr.reason,
        coalesce(rr.shortened_count, 0) as shortened, rr.alerts, rr.cost_usd,
        count(*) over (partition by r.content_date) as runs
    from runs r
    join run_results rr on rr.run_id = r.id
    where r.content_date between :first and :last and r.origin_run_id is null
    order by r.content_date, (rr.status = 'skipped'), r.started_at desc, r.id desc
    """
).bindparams(bindparam("first", type_=Date), bindparam("last", type_=Date))

_COLLECTED = text(
    """
    select o.run_id, ic.source_id as key, count(*) as total
    from observations o join item_contents ic on ic.id = o.content_id
    where o.run_id = any(:run_ids)
    group by o.run_id, ic.source_id
    """
).bindparams(bindparam("run_ids", type_=ARRAY(BigInteger)))

_DISCARDED = text(
    """
    select run_id, decision as key, count(*) as total
    from observations
    where run_id = any(:run_ids) and decision <> 'card'
    group by run_id, decision
    """
).bindparams(bindparam("run_ids", type_=ARRAY(BigInteger)))

_CARDS = text(
    """
    select d.run_id, pc.area_id as key, count(*) as total
    from days d join published_cards pc on pc.day_id = d.id
    where d.run_id = any(:run_ids)
    group by d.run_id, pc.area_id
    """
).bindparams(bindparam("run_ids", type_=ARRAY(BigInteger)))


def operation_by_day(store: PostgresHistoryStore, first: date, last: date) -> list[DayOperation]:
    """Resumo da operação, por dia, de `first` a `last`: itens coletados por fonte, descartes
    por motivo, cards por área, encurtamentos e alertas da última execução do dia que coletou
    (reprocessamentos não entram)."""
    with store.engine.connect() as connection:
        store.check_schema(connection)
        day_runs = connection.execute(_DAY_RUNS, {"first": first, "last": last}).all()
        params = {"run_ids": [row.id for row in day_runs]}
        grouped = [
            _counts(connection.execute(query, params).all())
            for query in (_COLLECTED, _DISCARDED, _CARDS)
        ]
    collected, discarded, cards = grouped
    return [
        DayOperation(
            content_date=row.content_date,
            external_id=row.external_id,
            status=row.status,
            reason=row.reason,
            runs=row.runs,
            collected_by_source=collected[row.id],
            discarded_by_reason=discarded[row.id],
            cards_by_area=cards[row.id],
            shortened=row.shortened,
            alerts=tuple(row.alerts),
            cost_usd=None if row.cost_usd is None else float(row.cost_usd),
        )
        for row in day_runs
    ]


def _counts(rows: Sequence[Any]) -> defaultdict[int, dict[str, int]]:
    counts: defaultdict[int, dict[str, int]] = defaultdict(dict)
    for row in rows:
        counts[row.run_id][row.key] = row.total
    return counts


@dataclass(frozen=True)
class VersionCard:
    position: int
    card_id: str
    title: str
    area_id: str


@dataclass(frozen=True)
class DayVersion:
    external_id: str
    origin_external_id: str | None
    """A execução cujos itens guardados originaram esta versão; None na versão coletada."""
    trigger: str
    started_at: datetime
    status: str
    model: str | None
    cost_usd: float | None
    confirmed: bool
    """Esta versão é a que o site passou a servir."""
    cards: tuple[VersionCard, ...]


_VERSIONS = text(
    """
    select d.id as day_id, r.external_id, o.external_id as origin_external_id, r.trigger,
           r.started_at, rr.status, rr.cost_usd, (p.day_id is not null) as confirmed,
           (select min(s.model) from summaries s where s.run_id = r.id) as model
    from days d
    join runs r on r.id = d.run_id
    join run_results rr on rr.run_id = r.id
    left join runs o on o.id = r.origin_run_id
    left join publications p on p.day_id = d.id
    where d.content_date = :content_date
    order by d.id
    """
).bindparams(bindparam("content_date", type_=Date))

_VERSION_CARDS = text(
    """
    select day_id, position, card_id, title, area_id
    from published_cards
    where day_id = any(:day_ids)
    order by day_id, position
    """
).bindparams(bindparam("day_ids", type_=ARRAY(BigInteger)))


def day_versions(store: PostgresHistoryStore, content_date: date) -> list[DayVersion]:
    """Todas as versões gravadas de um dia, da mais antiga à mais nova, com cards e custo."""
    with store.engine.connect() as connection:
        store.check_schema(connection)
        versions = connection.execute(_VERSIONS, {"content_date": content_date}).all()
        cards: defaultdict[int, list[VersionCard]] = defaultdict(list)
        if versions:
            params = {"day_ids": [row.day_id for row in versions]}
            for row in connection.execute(_VERSION_CARDS, params):
                cards[row.day_id].append(
                    VersionCard(row.position, row.card_id, row.title, row.area_id)
                )
    return [
        DayVersion(
            external_id=row.external_id,
            origin_external_id=row.origin_external_id,
            trigger=row.trigger,
            started_at=row.started_at,
            status=row.status,
            model=row.model,
            cost_usd=None if row.cost_usd is None else float(row.cost_usd),
            confirmed=row.confirmed,
            cards=tuple(cards[row.day_id]),
        )
        for row in versions
    ]
