"""Gera e grava um dia de verdade, como o job diário, para os testes de confirmação e consulta."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.domain.models import ContentItem
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import RunStart
from one_percent.history.site import SiteError
from one_percent.pipeline import run_pipeline
from one_percent.summarizer import Summarizer, SummaryBatch
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW
from tests.fake_sources import FakeSource, sources_covering_all_areas

CONFIG = load_config()


def publish_day(
    store: PostgresHistoryStore,
    out: Path,
    external_id: str,
    days: int = 0,
    extra_sources: Sequence[FakeSource] = (),
    summarizer: Summarizer | None = None,
) -> bytes:
    """Roda o pipeline (resumos falsos), grava no histórico e devolve o `latest.json` publicado.

    `extra_sources` entram com datas relativas a `NOW`, como as demais.
    """
    now = NOW + timedelta(days=days)
    report = run_pipeline(
        CONFIG,
        PipelineSettings(),
        _sources_at(now, extra_sources),
        summarizer or FakeSummarizer(),
        now,
        out,
        history=store,
        run=RunStart(external_id, "schedule", now.date(), "0.1.0", {}),
    )
    assert report.published
    return (out / "latest.json").read_bytes()


class FakeSite:
    """Site público falso: `get` devolve os bytes do caminho, None (404) ou falha."""

    def __init__(self, files: dict[str, bytes], failing: frozenset[str] = frozenset()) -> None:
        self.files = files
        self.failing = failing
        self.requested: list[str] = []

    def get(self, path: str) -> bytes | None:
        self.requested.append(path)
        if path in self.failing:
            raise SiteError(f"falha ao ler {path}")
        return self.files.get(path)


def _sources_at(now: datetime, extra: Sequence[FakeSource] = ()) -> list[FakeSource]:
    """Fontes cujos itens saíram de 1 a 3 h antes de `now`, para a janela de cada dia."""
    shift = now - NOW
    return [
        FakeSource(
            source.id,
            [replace(item, published_at=item.published_at + shift) for item in source.fetch(NOW)],
        )
        for source in [*sources_covering_all_areas(CONFIG), *extra]
    ]


def site_files(root: Path, offsets: list[int]) -> dict[str, bytes]:
    """O que o Pages serviria depois de publicar um dia em cada deslocamento (sem histórico)."""
    files: dict[str, bytes] = {}
    for offset in offsets:
        out = root / f"site{offset}"
        now = NOW + timedelta(days=offset)
        run_pipeline(
            CONFIG,
            PipelineSettings(),
            _sources_at(now),
            FakeSummarizer(),
            now,
            out,
        )
        files[f"daily/{now.date().isoformat()}.json"] = (
            out / "daily" / f"{now.date().isoformat()}.json"
        ).read_bytes()
    return files


class SpySummarizer:
    """Resume como o falso, anota o que recebeu e cobra um custo fixo."""

    def __init__(self, cost_usd: float = 0.0) -> None:
        self.received: list[ContentItem] = []
        self.calls = 0
        self._cost = cost_usd

    def summarize(self, items: Sequence[ContentItem]) -> SummaryBatch:
        self.calls += 1
        self.received.extend(items)
        batch = FakeSummarizer().summarize(items)
        return SummaryBatch(
            batch.summaries,
            attempts=batch.attempts,
            model="outro-modelo",
            prompt_version="v2",
            estimated_cost_usd=self._cost,
        )
