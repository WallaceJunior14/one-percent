"""Caracterização: o JSON publicado não muda quando o pipeline é dividido em etapas.

O dia abaixo tem itens fora da janela, duplicados, cortados pelo ranking e resumos que o LLM
não devolveu. O hash foi gravado antes da divisão em `collect_stage` e `process_stage`.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem
from one_percent.pipeline import run_pipeline
from one_percent.summarizer import SummaryBatch
from one_percent.summarizer.fake import FakeSummarizer
from tests import factories
from tests.factories import make_item

CONFIG = load_config()
EXPECTED_SHA256 = "2fa3f3fe17d0b322ff7976f8636791b27f10d59f22d7e37110680f5e51e073af"


class FakeSource:
    def __init__(self, id: str, items: list[ContentItem]) -> None:
        self.id = id
        self._items = items

    def fetch(self, now: datetime) -> list[ContentItem]:
        return self._items


class DroppingSummarizer(FakeSummarizer):
    """Não devolve resumo para cada quinto item, como um LLM que falha em parte do lote."""

    def summarize(self, items: Sequence[ContentItem]) -> SummaryBatch:
        batch = super().summarize(items)
        dropped = {card_id(item) for item in list(items)[::5]}
        kept = {key: value for key, value in batch.summaries.items() if key not in dropped}
        return SummaryBatch(kept, shortened_fields=1, estimated_cost_usd=0.01)


def _sources() -> list[FakeSource]:
    sources = []
    for area in CONFIG.areas:
        for subarea in area.subareas:
            kind = "paper" if area.id == "science" else "news"
            items = [
                make_item(
                    kind=kind, subarea_id=subarea.id, hours_ago=h, authors=("A",), venue="arXiv"
                )
                for h in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
            ]
            items.append(make_item(kind=kind, subarea_id=subarea.id, hours_ago=2000))
            items.append(replace(items[0], source_id="outra-fonte", source_weight=0.5))
            sources.append(FakeSource(subarea.id, items))
    return sources


def test_published_day_is_byte_identical_to_the_recorded_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(factories, "_counter", 0)

    report = run_pipeline(
        CONFIG, PipelineSettings(), _sources(), DroppingSummarizer(), factories.NOW, tmp_path
    )

    published = (tmp_path / "latest.json").read_bytes()
    assert report.published
    assert hashlib.sha256(published).hexdigest() == EXPECTED_SHA256
