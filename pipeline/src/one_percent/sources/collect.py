"""Coleta de todas as fontes, isolando falhas individuais."""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

from one_percent.config import PipelineConfig
from one_percent.domain.classify import classify_subarea
from one_percent.domain.models import ContentItem
from one_percent.sources import ContentSource, RetryPolicy, SourceFetchError
from one_percent.sources.arxiv import MIN_INTERVAL_SECONDS, ArxivSource
from one_percent.sources.biorxiv import BiorxivSource
from one_percent.sources.hf_papers import HfDailyPapersSource
from one_percent.sources.rate_limit import RateLimiter
from one_percent.sources.rss import RssSource

logger = logging.getLogger(__name__)

KeywordsByArea = Mapping[str, Mapping[str, Sequence[str]]]


MAX_REASON_LENGTH = 300


@dataclass(frozen=True)
class SourceFailure:
    source_id: str
    reason: str
    attempts: int


@dataclass(frozen=True)
class CollectResult:
    items: tuple[ContentItem, ...]
    failures: tuple[SourceFailure, ...] = ()

    @property
    def failed_sources(self) -> tuple[str, ...]:
        return tuple(failure.source_id for failure in self.failures)


def _failure(source_id: str, error: Exception) -> SourceFailure:
    if isinstance(error, SourceFetchError):
        return SourceFailure(source_id, str(error)[:MAX_REASON_LENGTH], error.attempts)
    # Erros inesperados podem carregar trechos do conteúdo: só o tipo vai para o histórico.
    return SourceFailure(source_id, type(error).__name__, 1)


def collect(
    sources: Iterable[ContentSource], now: datetime, keywords_by_area: KeywordsByArea
) -> CollectResult:
    """Busca cada fonte; uma falha é registrada e não impede as demais."""
    items: list[ContentItem] = []
    failures: list[SourceFailure] = []
    for source in sources:
        try:
            fetched = source.fetch(now)
        except Exception as error:
            logger.warning("fonte %s falhou: %s", source.id, error)
            failures.append(_failure(source.id, error))
            continue
        logger.info("fonte %s: %d itens", source.id, len(fetched))
        items.extend(
            classify_subarea(item, keywords_by_area.get(item.area_id, {})) for item in fetched
        )
    return CollectResult(items=tuple(items), failures=tuple(failures))


def build_sources(
    config: PipelineConfig,
    client: httpx.Client,
    *,
    paper_window: timedelta,
    arxiv_interval: float = MIN_INTERVAL_SECONDS,
    retry: RetryPolicy | None = None,
) -> list[ContentSource]:
    """Instancia o adapter de cada fonte; todas compartilham a mesma política de tentativas."""
    retry = retry or RetryPolicy()
    arxiv_limiter = RateLimiter(arxiv_interval)
    sources: list[ContentSource] = []
    for source in config.sources:
        match source.type:
            case "rss":
                sources.append(RssSource(source, client, retry=retry))
            case "arxiv":
                sources.append(ArxivSource(source, client, arxiv_limiter, retry))
            case "biorxiv":
                sources.append(BiorxivSource(source, client, retry, window=paper_window))
            case "hf_daily_papers":
                sources.append(HfDailyPapersSource(source, client, retry))
    return sources


def keywords_by_area(config: PipelineConfig) -> dict[str, dict[str, list[str]]]:
    return {area.id: area.keywords_by_subarea for area in config.areas}
