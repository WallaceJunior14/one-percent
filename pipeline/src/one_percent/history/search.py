"""Busca no histórico por texto e filtros (spec 003, H7).

Cards publicados: texto em `portuguese`, com o índice GIN de expressão de `published_cards`
(a expressão abaixo precisa ser igual à do índice). Itens coletados: `simple`, porque vêm em
vários idiomas. Todo valor entra como parâmetro da consulta.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlalchemy import text

from one_percent.history.postgres import PostgresHistoryStore

DEFAULT_LIMIT = 50

Status = Literal["published", "discarded"]

_CARDS = """
    select 'card' as origin, d.content_date, pc.title, pc.url, ic.source_id,
           pc.area_id, pc.subarea_id, pc.kind as item_type, 'card' as decision, pc.summary
    from published_cards pc
    join days d on d.id = pc.day_id
    left join item_contents ic on ic.id = pc.content_id
    where d.id = (
        -- a última versão confirmada de cada dia
        select d2.id from days d2 join publications p2 on p2.day_id = d2.id
        where d2.content_date = d.content_date
        order by p2.confirmed_at desc, d2.id desc limit 1
    )
      and (cast(:term as text) is null or
           to_tsvector('portuguese'::regconfig, (pc.title || ' '::text) || pc.summary)
           @@ websearch_to_tsquery('portuguese'::regconfig, :term))
      and (cast(:since as date) is null or d.content_date >= :since)
      and (cast(:until as date) is null or d.content_date <= :until)
      and (cast(:area as text) is null or pc.area_id = :area)
      and (cast(:subarea as text) is null or pc.subarea_id = :subarea)
      and (cast(:source as text) is null or ic.source_id = :source)
      and (cast(:item_type as text) is null or pc.kind = :item_type)
"""

_ITEMS = """
    select distinct 'item' as origin, r.content_date, ic.title, ic.url, ic.source_id,
           ic.area_id, ic.subarea_id, ic.kind as item_type, o.decision, ic.summary
    from observations o
    join runs r on r.id = o.run_id
    join item_contents ic on ic.id = o.content_id
    where o.decision <> 'card'
      -- só as execuções que coletaram: reprocessamentos não descrevem o dia
      and r.origin_run_id is null
      -- o item que virou card em qualquer tentativa do dia não é descarte
      and not exists (
          select 1 from observations oc
          join runs rc on rc.id = oc.run_id
          where oc.content_id = o.content_id and oc.decision = 'card'
            and rc.content_date = r.content_date and rc.origin_run_id is null
      )
      and (cast(:term as text) is null or
           to_tsvector('simple'::regconfig, ic.title || ' '::text || ic.summary)
           @@ websearch_to_tsquery('simple'::regconfig, :term))
      and (cast(:since as date) is null or r.content_date >= :since)
      and (cast(:until as date) is null or r.content_date <= :until)
      and (cast(:area as text) is null or ic.area_id = :area)
      and (cast(:subarea as text) is null or ic.subarea_id = :subarea)
      and (cast(:source as text) is null or ic.source_id = :source)
      and (cast(:item_type as text) is null or ic.kind = :item_type)
      and (cast(:decision as text) is null or o.decision = :decision)
"""


@dataclass(frozen=True)
class SearchFilters:
    since: date | None = None
    until: date | None = None
    area: str | None = None
    subarea: str | None = None
    source: str | None = None
    item_type: str | None = None
    """`news` ou `paper`."""
    decision: str | None = None
    """`card` para os publicados, ou o motivo do descarte."""
    status: Status | None = None
    """`published` (cards) ou `discarded` (itens que não viraram card)."""


@dataclass(frozen=True)
class SearchHit:
    origin: Literal["card", "item"]
    content_date: date
    title: str
    url: str
    source_id: str | None
    """Nulo em cards de dias importados do site, que não guardam o item coletado."""
    area_id: str
    subarea_id: str
    item_type: str
    decision: str
    summary: str


def search_history(
    store: PostgresHistoryStore,
    term: str | None,
    filters: SearchFilters | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[SearchHit]:
    """Cards confirmados e itens descartados que casam com o termo (título ou resumo) e filtros.

    O item que virou card aparece só como card. Sem termo, só os filtros valem. Do dia mais
    recente ao mais antigo.
    """
    filters = filters or SearchFilters()
    parts: list[str] = []
    if filters.decision in (None, "card") and filters.status in (None, "published"):
        parts.append(_CARDS)
    if filters.decision != "card" and filters.status in (None, "discarded"):
        parts.append(_ITEMS)
    if not parts:
        return []
    query = text(
        f"select * from ({' union all '.join(parts)}) hits "  # noqa: S608 - só fragmentos fixos
        "order by content_date desc, origin, title limit :limit"
    )
    params: dict[str, Any] = {
        "term": term or None,
        "since": filters.since,
        "until": filters.until,
        "area": filters.area,
        "subarea": filters.subarea,
        "source": filters.source,
        "item_type": filters.item_type,
        "decision": filters.decision,
        "limit": limit,
    }
    with store.engine.connect() as connection:
        store.check_schema(connection)
        rows = connection.execute(query, params).all()
    return [SearchHit(**row._mapping) for row in rows]
