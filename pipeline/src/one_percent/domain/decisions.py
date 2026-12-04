"""Decisão tomada sobre cada item coletado, e por quê."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from one_percent.domain.models import ContentItem

Decision = Literal[
    "card",
    "out_of_window",
    "duplicate",
    "already_published",
    "below_rank",
    "over_item_limit",
    "no_summary",
    "invalid_summary",
    "invalid_card",
]


@dataclass(frozen=True)
class ItemDecision:
    """O destino de um item coletado. Todo item tem exatamente um."""

    item: ContentItem
    decision: Decision
    related: ContentItem | None = None
    """Para `duplicate`, o item que ficou no lugar dele."""
    position: int | None = None
    """Posição no ranking da subárea, para os itens que chegaram a ser ranqueados."""
    score: float | None = None
    previous_date: date | None = None
    """Para `already_published`, o dia do card anterior que casou com o grupo do item."""
