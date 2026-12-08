"""Registros imutáveis que o pipeline entrega ao histórico.

Cada etapa devolve seu resultado e o `HistoryStore` grava tudo de uma vez ao final: nada aqui
conhece SQL, e nada é alterado depois de criado.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from one_percent.contract import contract_hash
from one_percent.domain.decisions import ItemDecision
from one_percent.domain.models import ContentItem
from one_percent.sources.collect import SourceFailure
from one_percent.summarizer import SummarizerError, SummaryAttempt

RunStatus = Literal["generated", "not_published", "skipped", "failed"]
StoredStatus = Literal["generated", "not_published", "skipped", "failed", "interrupted"]
"""`interrupted`: a execução começou e nunca gravou o resultado."""

MAX_REASON_LENGTH = 300


@dataclass(frozen=True)
class RunStart:
    external_id: str
    """Identifica a execução entre tentativas de gravar; único por processo."""
    trigger: str
    content_date: date
    pipeline_version: str
    params: Mapping[str, Any] = field(default_factory=dict)
    origin_external_id: str | None = None
    """Para um reprocessamento: a execução cujos itens guardados foram reusados."""


@dataclass(frozen=True)
class StageCounts:
    collected: int
    in_window: int
    unique: int
    selected: int
    summarized: int | None = None
    cards: int | None = None
    shortened: int | None = None
    """Nulos quando a execução falhou antes de chegar a essa etapa."""


@dataclass(frozen=True)
class PublishedCardRecord:
    card_id: str
    position: int
    url: str
    title: str
    original_title: str | None
    summary: str
    area_id: str
    subarea_id: str
    kind: str
    content: ContentItem | None = None
    """O item coletado que originou o card; None em dias importados."""


@dataclass(frozen=True)
class DayRecord:
    content_date: date
    content: str
    """O JSON do dia, exatamente como foi (ou seria) publicado."""
    content_hash: str
    schema_version: str
    contract_hash: str
    cards: tuple[PublishedCardRecord, ...]

    @classmethod
    def from_rendered(
        cls, day: Mapping[str, Any], rendered: str, cards: tuple[PublishedCardRecord, ...]
    ) -> "DayRecord":
        return cls(
            content_date=date.fromisoformat(day["date"]),
            content=rendered,
            content_hash=hashlib.sha256(rendered.encode()).hexdigest(),
            schema_version=str(day["schemaVersion"]),
            contract_hash=contract_hash(),
            cards=cards,
        )


@dataclass(frozen=True)
class RunOutcome:
    status: RunStatus
    reason: str | None = None
    counts: StageCounts | None = None
    decisions: tuple[ItemDecision, ...] = ()
    source_failures: tuple[SourceFailure, ...] = ()
    attempts: tuple[SummaryAttempt, ...] = ()
    model: str = ""
    prompt_version: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    """None = custo desconhecido (por exemplo, lote cancelado sem uso legível)."""
    alerts: tuple[str, ...] = ()
    compared_with_history: bool | None = None
    day: DayRecord | None = None


@dataclass(frozen=True)
class StoredRun:
    external_id: str
    status: StoredStatus
    reason: str | None = None


def describe_failure(error: BaseException) -> str:
    """Motivo curto de uma falha, sem traço de pilha."""
    return f"{type(error).__name__}: {error}"[:MAX_REASON_LENGTH]


def outcome_usage(error: BaseException) -> tuple[int | None, int | None, float | None]:
    """Tokens e custo já conhecidos quando a execução falhou; tudo None se não se sabe."""
    if isinstance(error, SummarizerError) and error.usage is not None:
        usage = error.usage
        return usage.input_tokens, usage.output_tokens, usage.cost_usd
    return None, None, None
