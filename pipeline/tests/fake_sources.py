"""Fontes falsas que cobrem todas as áreas da configuração, para testes do pipeline completo."""

from datetime import datetime

from one_percent.config import PipelineConfig
from one_percent.domain.models import ContentItem
from tests.factories import make_item


class FakeSource:
    def __init__(self, id: str, items: list[ContentItem]) -> None:
        self.id = id
        self._items = items

    def fetch(self, now: datetime) -> list[ContentItem]:
        return self._items


def sources_covering_all_areas(config: PipelineConfig) -> list[FakeSource]:
    sources = []
    for area in config.areas:
        for subarea in area.subareas:
            kind = "paper" if area.id == "science" else "news"
            items = [
                make_item(
                    kind=kind, subarea_id=subarea.id, hours_ago=h, authors=("A",), venue="arXiv"
                )
                for h in (1, 2, 3)
            ]
            sources.append(FakeSource(subarea.id, items))
    return sources
