"""Execução que falha depois da coleta ainda guarda o que foi coletado e decidido (H1-1, H1-2)."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.contract import ContractViolationError
from one_percent.domain.models import ContentItem
from one_percent.history.records import RunOutcome, RunStart
from one_percent.history.store import InMemoryHistoryStore
from one_percent.pipeline import run_pipeline
from one_percent.sources import SourceFetchError
from one_percent.summarizer import SummarizerError, SummaryBatch
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW
from tests.fake_sources import FakeSource, sources_covering_all_areas

CONFIG = load_config()
RUN = RunStart("run-1", "schedule", NOW.date(), "0.1.0")


class BrokenSource:
    id = "broken"

    def fetch(self, now: object) -> list[ContentItem]:
        raise SourceFetchError("broken: HTTP 503", attempts=3)


class FailingSummarizer:
    def summarize(self, items: Sequence[ContentItem]) -> SummaryBatch:
        raise SummarizerError("batch x: tempo esgotado")


def _failed_outcome(
    tmp_path: Path, summarizer: object, monkeypatch: pytest.MonkeyPatch | None = None
) -> tuple[RunOutcome, int]:
    store = InMemoryHistoryStore()
    sources: list[FakeSource | BrokenSource] = [*sources_covering_all_areas(CONFIG), BrokenSource()]
    collected = sum(len(s._items) for s in sources if isinstance(s, FakeSource))
    with pytest.raises((SummarizerError, ContractViolationError)):
        run_pipeline(
            CONFIG,
            PipelineSettings(),
            sources,
            summarizer,
            NOW,
            tmp_path,  # type: ignore[arg-type]
            history=store,
            run=RUN,
        )
    outcome = store.outcome("run-1")
    assert outcome is not None
    return outcome, collected


def test_summarizer_failure_keeps_items_decisions_counts_and_failed_sources(tmp_path: Path) -> None:
    outcome, collected = _failed_outcome(tmp_path, FailingSummarizer())

    assert outcome.status == "failed"
    assert len(outcome.decisions) == collected
    selected = [d for d in outcome.decisions if d.position is not None]
    assert selected
    assert {d.decision for d in selected} == {"no_summary"}
    assert outcome.counts is not None
    assert (outcome.counts.collected, outcome.counts.selected) == (collected, len(selected))
    assert outcome.counts.summarized is None and outcome.counts.cards is None
    assert [(f.source_id, f.attempts) for f in outcome.source_failures] == [("broken", 3)]
    assert not (tmp_path / "latest.json").exists()


def test_contract_violation_keeps_the_final_decisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_publish(*args: object) -> bool:
        raise ContractViolationError("1 violação")

    monkeypatch.setattr("one_percent.pipeline.publish", broken_publish)

    outcome, collected = _failed_outcome(tmp_path, FakeSummarizer())

    assert outcome.status == "failed"
    assert len(outcome.decisions) == collected
    assert "card" in {d.decision for d in outcome.decisions}
    assert outcome.counts is not None and outcome.counts.cards
    assert outcome.day is None
