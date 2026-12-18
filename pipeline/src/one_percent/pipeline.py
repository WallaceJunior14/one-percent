"""Orquestração: coletar → janela → deduplicar → excluir já publicados → ranquear → resumir →
montar → publicar.

O trabalho se divide em duas etapas, cada uma devolvendo um resultado imutável:
`collect_stage` (rede) e `process_stage` (tudo o que depende só dos itens). O histórico
(spec 003) é gravado a partir desses resultados, sem que as etapas conheçam o banco.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from one_percent.config import PipelineConfig
from one_percent.config.settings import PipelineSettings
from one_percent.domain.decisions import Decision, ItemDecision
from one_percent.domain.dedupe import dedupe_groups
from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem, RankedItem
from one_percent.domain.published import PublishedRef, exclude_published
from one_percent.domain.ranking import select_top
from one_percent.domain.window import is_within_window
from one_percent.history.records import (
    DayRecord,
    PublishedCardRecord,
    RunOutcome,
    RunStart,
    RunStatus,
    StageCounts,
    describe_failure,
    outcome_usage,
)
from one_percent.history.store import HistoryStore, NullHistoryStore
from one_percent.publishing.cards import build_card
from one_percent.publishing.day import (
    build_day,
    local_date,
    prune_old_days,
    publish,
    render_day,
)
from one_percent.sources import ContentSource
from one_percent.sources.collect import (
    CollectResult,
    SourceFailure,
    collect,
    keywords_by_area,
)
from one_percent.summarizer import Summarizer, SummaryBatch

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunReport:
    collected: int
    in_window: int
    unique: int
    selected: int
    summarized: int
    cards: int
    shortened_fields: int
    estimated_cost_usd: float
    failed_sources: tuple[str, ...]
    published: bool


@dataclass(frozen=True)
class ProcessResult:
    """O que a etapa de processamento decidiu, sem ter escrito nada em disco."""

    day: dict[str, Any]
    decisions: tuple[ItemDecision, ...]
    counts: StageCounts
    batch: SummaryBatch
    cards_by_id: dict[str, ContentItem]
    """Item coletado de cada card do dia, por `card_id`."""


def collect_stage(
    config: PipelineConfig, sources: Iterable[ContentSource], now: datetime
) -> CollectResult:
    return collect(sources, now, keywords_by_area(config))


def _decide_selected(cid: str, batch: SummaryBatch, card_ids: set[str]) -> Decision:
    if cid in batch.skipped:
        return "over_item_limit"
    if cid in card_ids:
        return "card"
    if cid in batch.summaries:
        return "invalid_card"
    attempt = next((a for a in batch.attempts if a.card_id == cid), None)
    if attempt is not None and attempt.status == "succeeded" and attempt.errors:
        return "invalid_summary"
    return "no_summary"


@dataclass(frozen=True)
class Selection:
    """O que a janela, a deduplicação e o ranking decidiram, antes de qualquer resumo."""

    decisions: tuple[ItemDecision, ...]
    """Decisões já definitivas: fora da janela, duplicados e abaixo do ranking."""
    ranked: tuple[RankedItem, ...]
    collected: int
    in_window: int
    unique: int

    def counts(self) -> StageCounts:
        return StageCounts(self.collected, self.in_window, self.unique, len(self.ranked))

    def without_summaries(self) -> tuple[ItemDecision, ...]:
        """Todas as decisões, para quando o resumo falhou: os ranqueados ficam sem resumo."""
        pending = (
            ItemDecision(r.item, "no_summary", position=r.rank, score=r.score) for r in self.ranked
        )
        return (*self.decisions, *pending)


def select_stage(
    settings: PipelineSettings,
    items: Sequence[ContentItem],
    now: datetime,
    published: Sequence[PublishedRef] = (),
) -> Selection:
    """Janela, deduplicação, exclusão do que já saiu em dias anteriores e ranking.

    A exclusão vem antes do ranking para que outros candidatos ocupem as vagas.
    """
    max_age = settings.content.windows.max_age
    decisions: list[ItemDecision] = []
    recent: list[ContentItem] = []
    for item in items:
        if is_within_window(item, now, max_age):
            recent.append(item)
        else:
            decisions.append(ItemDecision(item, "out_of_window"))

    all_groups = dedupe_groups(recent)
    unique = [group.kept for group in all_groups]
    for group in all_groups:
        decisions.extend(
            ItemDecision(duplicate, "duplicate", related=group.kept)
            for duplicate in group.duplicates
        )
    exclusion = exclude_published(
        all_groups,
        published,
        local_date(now, settings.content.zone),
        settings.history.repeat_window_days,
    )
    groups = exclusion.kept
    decisions.extend(
        ItemDecision(group.kept, "already_published", previous_date=ref.content_date)
        for group, ref in exclusion.removed
    )
    # Se o summarizer cortar itens por custo, perde os piores de cada subárea, não uma subárea.
    ranked = sorted(
        select_top([g.kept for g in groups], now), key=lambda r: (r.rank, r.item.subarea_id)
    )
    ranked_ids = {id(r.item) for r in ranked}
    decisions.extend(
        ItemDecision(group.kept, "below_rank")
        for group in groups
        if id(group.kept) not in ranked_ids
    )
    return Selection(tuple(decisions), tuple(ranked), len(items), len(recent), len(unique))


def summarize_stage(
    config: PipelineConfig,
    settings: PipelineSettings,
    selection: Selection,
    summarizer: Summarizer,
    now: datetime,
) -> ProcessResult:
    ranked = selection.ranked
    batch = summarizer.summarize([r.item for r in ranked])
    cards: list[dict[str, Any]] = []
    for r in ranked:
        summary = batch.summaries.get(card_id(r.item))
        if summary and (card := build_card(r, summary)):
            cards.append(card)

    day = build_day(now, config, settings.content, cards, settings.feed)
    card_ids = {card["id"] for card in day["cards"]}
    decisions = (
        *selection.decisions,
        *(
            ItemDecision(
                r.item,
                _decide_selected(card_id(r.item), batch, card_ids),
                position=r.rank,
                score=r.score,
            )
            for r in ranked
        ),
    )
    counts = replace(
        selection.counts(),
        summarized=len(batch.summaries),
        cards=len(day["cards"]),
        shortened=batch.shortened_fields,
    )
    cards_by_id = {card_id(r.item): r.item for r in ranked if card_id(r.item) in card_ids}
    return ProcessResult(day, decisions, counts, batch, cards_by_id)


def process_stage(
    config: PipelineConfig,
    settings: PipelineSettings,
    items: Sequence[ContentItem],
    summarizer: Summarizer,
    now: datetime,
) -> ProcessResult:
    selection = select_stage(settings, items, now)
    return summarize_stage(config, settings, selection, summarizer, now)


@dataclass(frozen=True)
class HistoryComparison:
    """O que a leitura dos dias anteriores entregou, e o que registrar sobre ela."""

    published: tuple[PublishedRef, ...] = ()
    compared: bool | None = None
    """True comparou com algum dia; False a leitura falhou; None desligada ou sem dias."""
    alerts: tuple[str, ...] = ()


COMPARISON_UNAVAILABLE = "comparação com dias anteriores indisponível: o dia foi publicado sem ela"


def read_previous_days(
    store: HistoryStore, settings: PipelineSettings, today: date
) -> HistoryComparison:
    """Lê os cards publicados em `[hoje - janela, ontem]`. Com janela 0, nem consulta o banco."""
    window = settings.history.repeat_window_days
    if window <= 0:
        return HistoryComparison()
    try:
        found = store.published_since(today - timedelta(days=window), today - timedelta(days=1))
    except Exception as error:  # a comparação é opcional (RNF-207)
        logger.warning("histórico: comparação não feita (%s)", type(error).__name__)
        found = None
    if found is None:
        return HistoryComparison(compared=False, alerts=(COMPARISON_UNAVAILABLE,))
    return HistoryComparison(found, compared=True if found else None)


def _day_record(day: dict[str, Any], rendered: str, result: ProcessResult) -> DayRecord:
    cards = tuple(
        PublishedCardRecord(
            card_id=card["id"],
            position=position,
            url=card["url"],
            title=card["title"],
            original_title=card.get("originalTitle"),
            summary=card["summary"],
            area_id=card["areaId"],
            subarea_id=card["subareaId"],
            kind=card["type"],
            content=result.cards_by_id.get(card["id"]),
        )
        for position, card in enumerate(day["cards"], start=1)
    )
    return DayRecord.from_rendered(day, rendered, cards)


def _prune_quietly(out_dir: Path, today: date, retention_days: int) -> None:
    """A poda é limpeza: se falhar, o dia já publicado não deve virar execução que falhou."""
    try:
        prune_old_days(out_dir, today, retention_days)
    except OSError as error:
        logger.warning("dias antigos não foram removidos de %s (%s)", out_dir, type(error).__name__)


def run_pipeline(
    config: PipelineConfig,
    settings: PipelineSettings,
    sources: Iterable[ContentSource],
    summarizer: Summarizer,
    now: datetime,
    out_dir: Path,
    history: HistoryStore | None = None,
    run: RunStart | None = None,
) -> RunReport:
    """Executa o dia inteiro e grava o resultado no histórico, se houver um.

    Uma falha do histórico nunca chega aqui como exceção: o `HistoryStore` entregue pelo CLI a
    isola. Qualquer erro do pipeline é registrado como execução que falhou e relançado.
    """
    store = history or NullHistoryStore()
    if run is not None:
        try:
            store.begin_run(run)
        except Exception as error:  # o histórico nunca impede o dia (RNF-207)
            logger.warning("histórico: início não gravado (%s)", type(error).__name__)
    collected: CollectResult | None = None
    selection: Selection | None = None
    result: ProcessResult | None = None
    comparison = HistoryComparison()
    try:
        collected = collect_stage(config, sources, now)
        comparison = read_previous_days(store, settings, local_date(now, settings.content.zone))
        selection = select_stage(settings, collected.items, now, comparison.published)
        result = summarize_stage(config, settings, selection, summarizer, now)
        content = settings.content
        rendered = render_day(result.day)
        published = publish(
            result.day, out_dir, content.min_cards.total, content.min_cards.per_group
        )
        if published:
            _prune_quietly(out_dir, local_date(now, content.zone), content.retention_days)
    except Exception as error:
        if run is not None:
            store.finish_run(run, failed_outcome(error, collected, selection, result, comparison))
        raise

    if run is not None:
        store.finish_run(
            run,
            completed_outcome(
                result,
                rendered,
                "generated" if published else "not_published",
                None if published else "below_minimum",
                collected.failures,
                comparison,
            ),
        )

    report = RunReport(
        collected=result.counts.collected,
        in_window=result.counts.in_window,
        unique=result.counts.unique,
        selected=result.counts.selected,
        summarized=result.counts.summarized or 0,
        cards=result.counts.cards or 0,
        shortened_fields=result.counts.shortened or 0,
        estimated_cost_usd=result.batch.estimated_cost_usd,
        failed_sources=collected.failed_sources,
        published=published,
    )
    logger.info("resumo da execução: %s", report)
    return report


def completed_outcome(
    result: ProcessResult,
    rendered: str,
    status: RunStatus,
    reason: str | None,
    source_failures: tuple[SourceFailure, ...],
    comparison: HistoryComparison,
) -> RunOutcome:
    """O resultado de uma execução que chegou até o dia montado, publicado ou não."""
    return RunOutcome(
        status=status,
        reason=reason,
        counts=result.counts,
        decisions=result.decisions,
        source_failures=source_failures,
        attempts=result.batch.attempts,
        model=result.batch.model,
        prompt_version=result.batch.prompt_version,
        input_tokens=result.batch.input_tokens,
        output_tokens=result.batch.output_tokens,
        cost_usd=result.batch.estimated_cost_usd,
        alerts=(*comparison.alerts, *result.batch.alerts),
        compared_with_history=comparison.compared,
        day=_day_record(result.day, rendered, result),
    )


def failed_outcome(
    error: Exception,
    collected: CollectResult | None,
    selection: Selection | None,
    result: ProcessResult | None,
    comparison: HistoryComparison,
) -> RunOutcome:
    """O que já se sabe de uma execução que falhou: itens, decisões, contagens e fontes."""
    usage = outcome_usage(error)
    if result is not None:  # falhou depois dos resumos (por exemplo, contrato violado)
        decisions, counts = result.decisions, result.counts
    elif selection is not None:  # falhou durante os resumos
        decisions, counts = selection.without_summaries(), selection.counts()
    else:
        decisions, counts = (), None
    cost = usage[2]
    if cost is None and result is not None:
        cost = result.batch.estimated_cost_usd
    if cost is None and selection is None:
        cost = 0.0  # falhou antes de qualquer chamada ao LLM: custo zero conhecido
    return RunOutcome(
        status="failed",
        reason=describe_failure(error),
        counts=counts,
        decisions=decisions,
        source_failures=collected.failures if collected else (),
        alerts=(*comparison.alerts, *(result.batch.alerts if result else ())),
        compared_with_history=comparison.compared,
        attempts=result.batch.attempts if result else (),
        model=result.batch.model if result else "",
        prompt_version=result.batch.prompt_version if result else "",
        input_tokens=usage[0]
        if usage[0] is not None
        else (result.batch.input_tokens if result else None),
        output_tokens=usage[1]
        if usage[1] is not None
        else (result.batch.output_tokens if result else None),
        cost_usd=cost,
    )
