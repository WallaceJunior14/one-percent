"""Avaliação semanal de qualidade dos cards (spec 003, H6).

A avaliação fica em `card_reviews`, ligada ao card publicado; o dia e o modelo vêm do próprio
card (o resumo que o gerou). Gravar exige a credencial `history_writer` (só INSERT); relatório
e amostra só leem.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import zip_longest

from sqlalchemy import Date, bindparam, insert, text

from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.schema import REVIEW_VERDICTS, card_reviews

UNKNOWN_MODEL = "unknown"
"""Cards de dias importados do site não têm resumo guardado, logo não têm modelo."""
DEFAULT_SAMPLE_SIZE = 10
"""A meta da spec 001 é de no máximo 1 impreciso em 10 cards conferidos por semana."""


@dataclass(frozen=True)
class ReviewRecord:
    published_card_id: int
    card_id: str
    content_date: date
    model: str
    verdict: str


@dataclass(frozen=True)
class RateRow:
    week_start: date
    """Segunda-feira da semana do dia em que o card foi publicado."""
    model: str
    reviewed: int
    inaccurate: int

    @property
    def rate(self) -> float:
        return self.inaccurate / self.reviewed


@dataclass(frozen=True)
class SampleCard:
    id: int
    """Identificador para `history review`."""
    card_id: str
    content_date: date
    title: str
    url: str
    area_id: str
    kind: str
    model: str


_CARD = text(
    """
    select pc.id, pc.card_id, d.content_date, coalesce(s.model, :unknown) as model,
           exists (select 1 from publications p where p.day_id = d.id) as published
    from published_cards pc
    join days d on d.id = pc.day_id
    left join summaries s on s.id = pc.summary_id
    where pc.id = :id
    """
)

_RATES = text(
    """
    with latest as (
        select distinct on (published_card_id) published_card_id, verdict
        from card_reviews
        order by published_card_id, reviewed_at desc, id desc
    )
    select date_trunc('week', d.content_date)::date as week_start,
           coalesce(s.model, :unknown) as model,
           count(*) as reviewed,
           count(*) filter (where l.verdict = 'inaccurate') as inaccurate
    from latest l
    join published_cards pc on pc.id = l.published_card_id
    join days d on d.id = pc.day_id
    join publications p on p.day_id = d.id
    left join summaries s on s.id = pc.summary_id
    where (cast(:since as date) is null or d.content_date >= :since)
      and (cast(:until as date) is null or d.content_date <= :until)
    group by 1, 2
    order by 1, 2
    """
).bindparams(bindparam("since", type_=Date), bindparam("until", type_=Date))

_CANDIDATES = text(
    """
    select pc.id, pc.card_id, d.content_date, pc.title, pc.url, pc.area_id, pc.kind,
           coalesce(s.model, :unknown) as model
    from published_cards pc
    join days d on d.id = pc.day_id
    join publications p on p.day_id = d.id
    left join summaries s on s.id = pc.summary_id
    where d.content_date between :first and :last
      and not exists (select 1 from card_reviews cr where cr.published_card_id = pc.id)
    """
).bindparams(bindparam("first", type_=Date), bindparam("last", type_=Date))


def record_review(
    store: PostgresHistoryStore, published_card_id: int, verdict: str, notes: str | None
) -> ReviewRecord:
    """Grava a avaliação de um card publicado. Avaliar de novo grava outra linha: vale a última."""
    if verdict not in REVIEW_VERDICTS:
        raise ValueError(f"veredito inválido: {verdict} (use {' ou '.join(REVIEW_VERDICTS)})")
    with store.engine.begin() as connection:
        store.check_schema(connection)
        card = connection.execute(
            _CARD, {"id": published_card_id, "unknown": UNKNOWN_MODEL}
        ).first()
        if card is None:
            raise LookupError(f"card publicado {published_card_id} não encontrado")
        if not card.published:
            raise LookupError(
                f"o card {published_card_id} não foi publicado (rascunho ou dia sem confirmação)"
            )
        connection.execute(
            insert(card_reviews).values(
                published_card_id=published_card_id, verdict=verdict, notes=notes
            )
        )
    return ReviewRecord(published_card_id, card.card_id, card.content_date, card.model, verdict)


def review_rates(
    store: PostgresHistoryStore, since: date | None = None, until: date | None = None
) -> list[RateRow]:
    """Taxa de imprecisão por semana e por modelo, com a última avaliação de cada card."""
    with store.engine.connect() as connection:
        store.check_schema(connection)
        rows = connection.execute(
            _RATES, {"since": since, "until": until, "unknown": UNKNOWN_MODEL}
        ).all()
    return [RateRow(row.week_start, row.model, row.reviewed, row.inaccurate) for row in rows]


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def sample_cards(
    store: PostgresHistoryStore, week_of: date, size: int = DEFAULT_SAMPLE_SIZE
) -> list[SampleCard]:
    """Cards publicados na semana de `week_of`, ainda sem avaliação, de áreas e tipos variados.

    Pega um card de cada área antes de repetir uma, alternando os tipos dentro da área. A escolha
    dentro de cada grupo é determinística (por hash do card), então a amostra se repete.
    """
    first = week_start(week_of)
    params = {"first": first, "last": first + timedelta(days=6), "unknown": UNKNOWN_MODEL}
    with store.engine.connect() as connection:
        store.check_schema(connection)
        rows = connection.execute(_CANDIDATES, params).all()
    candidates = [SampleCard(*row) for row in rows]

    by_area: defaultdict[str, defaultdict[str, list[SampleCard]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for card in sorted(candidates, key=lambda c: hashlib.sha256(c.card_id.encode()).hexdigest()):
        by_area[card.area_id][card.kind].append(card)
    queues = [
        [c for round_ in zip_longest(*(kinds[k] for k in sorted(kinds))) for c in round_ if c]
        for _, kinds in sorted(by_area.items())
    ]
    varied = [c for round_ in zip_longest(*queues) for c in round_ if c]
    return varied[:size]
