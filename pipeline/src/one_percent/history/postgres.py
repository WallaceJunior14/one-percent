"""`PostgresHistoryStore`: grava cada execução numa única transação.

Usa só o que `history_writer` pode: SELECT e INSERT (com `ON CONFLICT DO NOTHING`). Cada operação
abre e fecha a sua conexão, então nada fica aberto enquanto o LLM trabalha.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection, Engine, func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from one_percent.domain.decisions import ItemDecision
from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem
from one_percent.domain.normalize import canonical_url
from one_percent.domain.published import PublishedRef
from one_percent.history.database import create_history_engine
from one_percent.history.migrate import expected_revision
from one_percent.history.records import RunOutcome, RunStart, StoredRun, StoredStatus
from one_percent.history.rows import content_hash, content_values, observation_values
from one_percent.history.schema import (
    days,
    item_contents,
    items,
    observations,
    publications,
    published_cards,
    run_results,
    runs,
    source_failures,
    summaries,
)

LEGACY_REVISIONS = frozenset({"0002"})
"""Revisões anteriores ao código atual que ele ainda aceita, até a migração nova ser aplicada.

Na 0002 não existe `observations.previous_date`: a coluna só é gravada nas revisões seguintes.
"""


class HistorySchemaError(RuntimeError):
    """O banco está numa versão do esquema diferente da que este código espera."""


@dataclass(frozen=True)
class StoreTimeouts:
    connect_seconds: float = 10.0
    total_seconds: float = 60.0


class PostgresHistoryStore:
    def __init__(self, url: str, timeouts: StoreTimeouts | None = None) -> None:
        timeouts = timeouts or StoreTimeouts()
        self._engine = create_history_engine(
            url,
            connect_timeout=timeouts.connect_seconds,
            statement_timeout=timeouts.total_seconds,
        )

    @property
    def engine(self) -> Engine:
        return self._engine

    def begin_run(self, run: RunStart) -> None:
        with self._engine.begin() as connection:
            self.check_schema(connection)
            _run_id(connection, run)

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        with self._engine.begin() as connection:
            revision = self.check_schema(connection)
            run_id = _run_id(connection, run)
            if connection.scalar(
                select(run_results.c.run_id).where(run_results.c.run_id == run_id)
            ):
                return
            _write_outcome(connection, run_id, outcome, revision not in LEGACY_REVISIONS)

    def list_runs(self) -> tuple[StoredRun, ...]:
        query = (
            select(runs.c.external_id, run_results.c.status, run_results.c.reason)
            .select_from(runs.outerjoin(run_results, run_results.c.run_id == runs.c.id))
            .order_by(runs.c.id)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
        stored: list[StoredRun] = []
        for external_id, status, reason in rows:
            state: StoredStatus = status if status is not None else "interrupted"
            stored.append(StoredRun(external_id, state, reason))
        return tuple(stored)

    def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...]:
        """Cards dos dias confirmados em `[first, last]`, numa leitura só.

        O título original é o do item de origem; sem ele (dia importado), o `original_title` do
        card, e por fim o próprio título.
        """
        query = (
            select(
                published_cards.c.card_id,
                published_cards.c.url,
                func.coalesce(
                    item_contents.c.title, published_cards.c.original_title, published_cards.c.title
                ),
                published_cards.c.subarea_id,
                days.c.content_date,
            )
            .select_from(
                published_cards.join(days, days.c.id == published_cards.c.day_id)
                .join(publications, publications.c.day_id == days.c.id)
                .outerjoin(item_contents, item_contents.c.id == published_cards.c.content_id)
            )
            .where(days.c.content_date >= first, days.c.content_date <= last)
        )
        with self._engine.connect() as connection:
            self.check_schema(connection)
            rows = connection.execute(query).all()
        return tuple(PublishedRef(*row) for row in rows)

    @staticmethod
    def check_schema(connection: Connection) -> str:
        """Devolve a revisão do banco; recusa as que o código não conhece."""
        found = connection.scalar(text("select version_num from alembic_version"))
        if found != expected_revision() and found not in LEGACY_REVISIONS:
            raise HistorySchemaError(f"esquema na revisão {found}, esperada {expected_revision()}")
        return str(found)


def _run_id(connection: Connection, run: RunStart) -> int:
    query = select(runs.c.id).where(runs.c.external_id == run.external_id)
    found = connection.scalar(query)
    if found is None:
        origin_id = (
            connection.scalar(select(runs.c.id).where(runs.c.external_id == run.origin_external_id))
            if run.origin_external_id
            else None
        )
        connection.execute(
            pg_insert(runs)
            .values(
                external_id=run.external_id,
                trigger=run.trigger,
                content_date=run.content_date,
                pipeline_version=run.pipeline_version,
                params=dict(run.params),
                origin_run_id=origin_id,
            )
            .on_conflict_do_nothing(index_elements=["external_id"])
        )
        found = connection.scalar(query)
    assert found is not None  # noqa: S101 - o insert acima garante a linha
    return int(found)


def _ids(connection: Connection, table: Any, key: str, values: list[str]) -> dict[str, int]:
    if not values:
        return {}
    column = table.c[key]
    rows = connection.execute(select(column, table.c.id).where(column.in_(values))).all()
    return {row[0]: int(row[1]) for row in rows}


def _write_outcome(
    connection: Connection, run_id: int, outcome: RunOutcome, has_previous_date: bool
) -> None:
    decisions = sorted(outcome.decisions, key=lambda d: d.decision == "duplicate")
    day = outcome.day

    urls: dict[str, str] = {card_id(d.item): canonical_url(d.item.url) for d in decisions}
    if day is not None:
        urls.update({c.card_id: canonical_url(c.url) for c in day.cards})
    if urls:
        connection.execute(
            pg_insert(items).on_conflict_do_nothing(),
            [{"card_id": cid, "canonical_url": url} for cid, url in urls.items()],
        )
    item_ids = _ids(connection, items, "card_id", list(urls))

    contents: dict[str, ContentItem] = {content_hash(d.item): d.item for d in decisions}
    if day is not None:
        contents.update({content_hash(c.content): c.content for c in day.cards if c.content})
    if contents:
        connection.execute(
            pg_insert(item_contents).on_conflict_do_nothing(index_elements=["content_hash"]),
            [content_values(item, item_ids[card_id(item)]) for item in contents.values()],
        )
    content_ids = _ids(connection, item_contents, "content_hash", list(contents))

    _write_observations(connection, run_id, decisions, content_ids, has_previous_date)

    summary_ids = _insert_summaries(connection, run_id, outcome, item_ids)

    if day is not None:
        day_id = connection.execute(
            insert(days)
            .values(
                run_id=run_id,
                content_date=day.content_date,
                content=day.content,
                content_hash=day.content_hash,
                schema_version=day.schema_version,
                contract_hash=day.contract_hash,
            )
            .returning(days.c.id)
        ).scalar_one()
        if day.cards:
            connection.execute(
                insert(published_cards),
                [
                    {
                        "day_id": day_id,
                        "item_id": item_ids[c.card_id],
                        "summary_id": summary_ids.get(c.card_id) if c.content else None,
                        "content_id": content_ids[content_hash(c.content)] if c.content else None,
                        "position": c.position,
                        "card_id": c.card_id,
                        "url": c.url,
                        "title": c.title,
                        "original_title": c.original_title,
                        "summary": c.summary,
                        "area_id": c.area_id,
                        "subarea_id": c.subarea_id,
                        "kind": c.kind,
                    }
                    for c in day.cards
                ],
            )

    if outcome.source_failures:
        connection.execute(
            insert(source_failures),
            [
                {
                    "run_id": run_id,
                    "source_id": f.source_id,
                    "reason": f.reason,
                    "attempts": f.attempts,
                }
                for f in outcome.source_failures
            ],
        )

    counts = outcome.counts
    connection.execute(
        insert(run_results).values(
            run_id=run_id,
            status=outcome.status,
            reason=outcome.reason,
            collected_count=counts.collected if counts else None,
            in_window_count=counts.in_window if counts else None,
            unique_count=counts.unique if counts else None,
            selected_count=counts.selected if counts else None,
            summarized_count=counts.summarized if counts else None,
            card_count=counts.cards if counts else None,
            shortened_count=counts.shortened if counts else None,
            compared_with_history=outcome.compared_with_history,
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            cost_usd=outcome.cost_usd,
            alerts=list(outcome.alerts),
        )
    )


def _insert_summaries(
    connection: Connection, run_id: int, outcome: RunOutcome, item_ids: dict[str, int]
) -> dict[str, int]:
    """Todos os resumos num único comando; `sort_by_parameter_order` liga cada id ao seu item."""
    attempts = [a for a in outcome.attempts if a.card_id in item_ids]
    if not attempts:
        return {}
    rows = [
        {
            "run_id": run_id,
            "item_id": item_ids[a.card_id],
            "model": outcome.model or "unknown",
            "prompt_version": outcome.prompt_version or "unknown",
            "raw_response": a.raw_response,
            "final_text": a.final_text,
            "errors": list(a.errors) or ([a.status] if a.status != "succeeded" else []),
            "shortened_fields": list(a.shortened_fields),
            "input_tokens": a.input_tokens,
            "output_tokens": a.output_tokens,
        }
        for a in attempts
    ]
    result = connection.execute(
        insert(summaries).returning(summaries.c.id, sort_by_parameter_order=True), rows
    )
    return {a.card_id: int(row[0]) for a, row in zip(attempts, result.all(), strict=True)}


def _write_observations(
    connection: Connection,
    run_id: int,
    decisions: list[ItemDecision],
    content_ids: dict[str, int],
    has_previous_date: bool,
) -> None:
    rows: dict[int, dict[str, Any]] = {}
    for d in decisions:
        content_id = content_ids[content_hash(d.item)]
        if content_id in rows:  # o mesmo conteúdo duas vezes na execução: vale a primeira decisão
            continue
        related = content_ids[content_hash(d.related)] if d.related else None
        rows[content_id] = observation_values(
            d.item,
            run_id,
            content_id,
            d.decision,
            related_content_id=related,
            position=d.position,
            score=d.score,
            previous_date=d.previous_date,
        )
        if not has_previous_date:
            del rows[content_id]["previous_date"]
    if rows:
        connection.execute(pg_insert(observations).on_conflict_do_nothing(), list(rows.values()))
