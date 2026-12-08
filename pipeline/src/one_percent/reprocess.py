"""Reprocessamento (spec 003, H5): refaz resumo e cards de um dia a partir dos itens guardados.

Não coleta das fontes e não publica nada: grava uma nova execução (`origin_run_id` aponta
para a original) com uma nova versão do dia. A original fica como está.
"""

import logging
from dataclasses import dataclass

from one_percent.config import PipelineConfig
from one_percent.config.settings import PipelineSettings
from one_percent.contract import validate_daily_content
from one_percent.history.records import RunStart
from one_percent.history.store import HistoryStore
from one_percent.history.stored_run import StoredRunItems
from one_percent.pipeline import (
    HistoryComparison,
    ProcessResult,
    Selection,
    completed_outcome,
    failed_outcome,
    read_previous_days,
    select_stage,
    summarize_stage,
)
from one_percent.publishing.day import local_date, render_day
from one_percent.summarizer import Summarizer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReprocessReport:
    cards: int
    estimated_cost_usd: float


def reprocess_stored(
    config: PipelineConfig,
    settings: PipelineSettings,
    stored: StoredRunItems,
    summarizer: Summarizer,
    history: HistoryStore,
    run: RunStart,
) -> ReprocessReport:
    """Janela, deduplicação, ranking e resumo sobre `stored.items`, com a data de referência
    original. Uma falha é gravada como execução que falhou e relançada."""
    now = stored.reference_time
    history.begin_run(run)
    selection: Selection | None = None
    result: ProcessResult | None = None
    comparison = HistoryComparison()
    try:
        comparison = read_previous_days(history, settings, local_date(now, settings.content.zone))
        selection = select_stage(settings, stored.items, now, comparison.published)
        result = summarize_stage(config, settings, selection, summarizer, now)
        validate_daily_content(result.day)
    except Exception as error:
        history.finish_run(run, failed_outcome(error, None, selection, result, comparison))
        raise
    history.finish_run(
        run, completed_outcome(result, render_day(result.day), "generated", None, (), comparison)
    )
    return ReprocessReport(result.counts.cards or 0, result.batch.estimated_cost_usd)
