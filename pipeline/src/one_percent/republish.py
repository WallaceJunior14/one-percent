"""Republicação (spec 003, H5-3): coloca no site uma versão guardada do dia atual.

Não chama o LLM nem as fontes. O dia passa pela mesma validação do contrato e pelo mesmo
mínimo de cards de uma execução diária (`publish`).
"""

import json
import logging
from datetime import date
from pathlib import Path

from one_percent.config.settings import ContentSettings
from one_percent.publishing.day import publish, render_day

logger = logging.getLogger(__name__)


class PastDayError(ValueError):
    """Só o dia atual pode ser republicado: um dia passado nunca substitui o conteúdo atual."""


def republish_day(content: str, out_dir: Path, today: date, settings: ContentSettings) -> bool:
    """Grava a versão em `out_dir`; False, sem escrever nada, se ela não atinge o mínimo.

    Lança `PastDayError` se o dia não é `today` e `ContractViolationError` se o conteúdo
    guardado não respeita o contrato.
    """
    day = json.loads(content)
    if day.get("date") != today.isoformat():
        raise PastDayError(
            f"a versão é do dia {day.get('date')}; só o dia atual ({today.isoformat()}) "
            "pode ser republicado"
        )
    if render_day(day) != content:
        # A confirmação pelo hash só acontece se o site servir exatamente o texto guardado.
        logger.warning("o JSON publicado difere do texto guardado; o hash não vai confirmar o dia")
    return publish(day, out_dir, settings.min_cards.total, settings.min_cards.per_group)
