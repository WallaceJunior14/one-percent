import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from one_percent import cli
from one_percent.config import load_config
from one_percent.config.settings import ContentSettings, HistorySettings, PipelineSettings
from one_percent.contract import validate_daily_content
from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem
from one_percent.domain.published import PublishedRef
from one_percent.history.guard import GuardedHistoryStore
from one_percent.history.records import RunStart
from one_percent.history.store import InMemoryHistoryStore
from one_percent.pipeline import run_pipeline, select_stage
from one_percent.summarizer import SummaryBatch
from one_percent.summarizer.fake import FakeSummarizer
from tests import factories
from tests.factories import NOW, make_item
from tests.helpers import fixture_bytes

CONFIG = load_config()
SETTINGS = PipelineSettings()


class FakeSource:
    def __init__(self, id: str, items: list[ContentItem]) -> None:
        self.id = id
        self._items = items

    def fetch(self, now: datetime) -> list[ContentItem]:
        return self._items


def _sources_covering_all_areas() -> list[FakeSource]:
    sources = []
    for area in CONFIG.areas:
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


def test_pipeline_publishes_a_valid_day(tmp_path: Path) -> None:
    report = run_pipeline(
        CONFIG, SETTINGS, _sources_covering_all_areas(), FakeSummarizer(), NOW, tmp_path
    )

    assert report.published
    day = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    validate_daily_content(day)
    assert len(day["cards"]) == report.cards >= 15
    assert {story["areaId"] for story in day["stories"]} == {area.id for area in CONFIG.areas}


def test_pipeline_summarizes_best_ranked_items_first(tmp_path: Path) -> None:
    class RecordingSummarizer(FakeSummarizer):
        def __init__(self) -> None:
            super().__init__()
            self.seen: list[ContentItem] = []

        def summarize(self, items):  # type: ignore[no-untyped-def]
            self.seen = list(items)
            return super().summarize(items)

    summarizer = RecordingSummarizer()
    run_pipeline(CONFIG, SETTINGS, _sources_covering_all_areas(), summarizer, NOW, tmp_path)

    subareas_in_first_round = {item.subarea_id for item in summarizer.seen[:16]}
    assert len(subareas_in_first_round) == 16


def test_reports_estimated_cost(tmp_path: Path) -> None:
    class CostlySummarizer(FakeSummarizer):
        def summarize(self, items):  # type: ignore[no-untyped-def]
            batch = super().summarize(items)
            return SummaryBatch(batch.summaries, estimated_cost_usd=0.12, shortened_fields=2)

    report = run_pipeline(
        CONFIG, SETTINGS, _sources_covering_all_areas(), CostlySummarizer(), NOW, tmp_path
    )

    assert report.estimated_cost_usd == 0.12
    assert report.shortened_fields == 2


def test_uses_configured_retention(tmp_path: Path) -> None:
    daily = tmp_path / "daily"
    daily.mkdir()
    for name in ["2026-10-29.json", "2026-10-31.json"]:
        (daily / name).write_text("{}", encoding="utf-8")
    settings = PipelineSettings(content=ContentSettings(retention_days=1))

    run_pipeline(CONFIG, settings, _sources_covering_all_areas(), FakeSummarizer(), NOW, tmp_path)

    assert sorted(p.name for p in daily.iterdir()) == ["2026-10-31.json", "2026-11-01.json"]


def _mocked_network(request: httpx.Request) -> httpx.Response:
    fixture = {
        "export.arxiv.org": "arxiv.xml",
        "api.biorxiv.org": "biorxiv.json",
        "huggingface.co": "hf_daily_papers.json",
    }.get(request.url.host, "rss_basic.xml")
    return httpx.Response(200, content=fixture_bytes(fixture))


def test_cli_fake_run_with_mocked_network_keeps_previous_day_when_too_few_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(
        cli,
        "make_http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(_mocked_network)),
    )
    monkeypatch.setattr(cli, "make_arxiv_interval", lambda: 0.0)
    now = datetime(2026, 11, 1, 10, 0, tzinfo=UTC).isoformat()

    exit_code = cli.main(["run", "--fake", "--out", str(tmp_path), "--now", now])

    assert exit_code == 1
    assert not (tmp_path / "latest.json").exists()
    assert "não publicado" in caplog.text


PIPELINE_OUTPUT_FIXTURE = (
    Path(__file__).resolve().parents[3] / "contracts" / "examples" / "pipeline-output.json"
)


def test_pipeline_output_fixture_is_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A saída real do pipeline que o app usa nos testes de compatibilidade.

    Para regenerar depois de mudar o formato: `ONE_PERCENT_REGENERATE_FIXTURES=1 pytest`.
    """
    monkeypatch.setattr(factories, "_counter", 0)  # mesma saída em qualquer ordem de testes
    run_pipeline(CONFIG, SETTINGS, _sources_covering_all_areas(), FakeSummarizer(), NOW, tmp_path)
    produced = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    text = json.dumps(produced, ensure_ascii=False, indent=2) + "\n"

    if os.environ.get("ONE_PERCENT_REGENERATE_FIXTURES") == "1":
        PIPELINE_OUTPUT_FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    assert PIPELINE_OUTPUT_FIXTURE.read_text(encoding="utf-8") == text


def test_process_stage_runs_from_given_items() -> None:
    from one_percent.pipeline import collect_stage, process_stage

    sources = _sources_covering_all_areas()
    collected = collect_stage(CONFIG, sources, NOW)

    result = process_stage(CONFIG, SETTINGS, collected.items, FakeSummarizer(), NOW)

    assert result.counts.collected == len(collected.items)
    assert result.counts.cards == len(result.day["cards"]) >= 15
    assert len(result.decisions) == len(collected.items)
    validate_daily_content(result.day)


# --- Sem repetir dias anteriores (spec 003, H4) ---

YESTERDAY = date(2026, 10, 31)
RUN = RunStart("run-1", "manual", date(2026, 11, 1), "0.1.0")


def _ref_of(item: ContentItem, content_date: date = YESTERDAY) -> PublishedRef:
    return PublishedRef(
        card_id=card_id(item),
        url=item.url,
        original_title=item.title,
        subarea_id=item.subarea_id,
        content_date=content_date,
    )


def _all_items(sources: list[FakeSource]) -> list[ContentItem]:
    return [item for source in sources for item in source.fetch(NOW)]


def _published_cards(out: Path) -> set[str]:
    day = json.loads((out / "latest.json").read_text(encoding="utf-8"))
    return {card["id"] for card in day["cards"]}


def test_fills_slots_with_other_candidates() -> None:
    sources = _sources_covering_all_areas()
    extra = [make_item(subarea_id="tech.ai", hours_ago=4 + n, authors=("A",)) for n in range(8)]
    items = [*_all_items(sources), *extra]
    top = min((i for i in items if i.subarea_id == "tech.ai"), key=lambda i: i.published_at)

    selection = select_stage(SETTINGS, items, NOW, [_ref_of(top)])

    ranked_ai = [r.item for r in selection.ranked if r.item.subarea_id == "tech.ai"]
    assert top not in ranked_ai
    assert len(ranked_ai) == 8
    [removed] = [d for d in selection.decisions if d.decision == "already_published"]
    assert (removed.item.url, removed.previous_date) == (top.url, YESTERDAY)
    assert selection.counts().unique == len(selection.ranked) + sum(
        1 for d in selection.decisions if d.decision in ("already_published", "below_rank")
    )


def test_publishes_without_the_cards_of_previous_days(tmp_path: Path) -> None:
    sources = _sources_covering_all_areas()
    repeated = _all_items(sources)[0]
    store = InMemoryHistoryStore([_ref_of(repeated)])

    report = run_pipeline(
        CONFIG, SETTINGS, sources, FakeSummarizer(), NOW, tmp_path, history=store, run=RUN
    )

    assert report.published
    assert card_id(repeated) not in _published_cards(tmp_path)
    outcome = store.outcome("run-1")
    assert outcome is not None and outcome.compared_with_history is True
    assert [d.decision for d in outcome.decisions].count("already_published") == 1


def test_rerun_of_same_day_keeps_its_cards(tmp_path: Path) -> None:
    sources = _sources_covering_all_areas()
    items = _all_items(sources)
    store = InMemoryHistoryStore([_ref_of(i, content_date=NOW.date()) for i in items])

    report = run_pipeline(
        CONFIG, SETTINGS, sources, FakeSummarizer(), NOW, tmp_path, history=store, run=RUN
    )

    assert report.published
    assert {card_id(i) for i in items} >= _published_cards(tmp_path) != set()
    outcome = store.outcome("run-1")
    assert outcome is not None
    assert "already_published" not in {d.decision for d in outcome.decisions}


def test_zero_window_does_not_read_the_history(tmp_path: Path) -> None:
    sources = _sources_covering_all_areas()
    store = InMemoryHistoryStore([_ref_of(_all_items(sources)[0])])
    settings = PipelineSettings(history=HistorySettings(repeat_window_days=0))

    run_pipeline(CONFIG, settings, sources, FakeSummarizer(), NOW, tmp_path, history=store, run=RUN)

    assert store.published_queries == 0
    outcome = store.outcome("run-1")
    assert outcome is not None and outcome.compared_with_history is None


def test_publishes_without_comparison_when_history_is_unavailable(tmp_path: Path) -> None:
    class BrokenReads(InMemoryHistoryStore):
        def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...] | None:
            raise ConnectionError("fora do ar")

    alerts: list[str] = []
    inner = BrokenReads()
    store = GuardedHistoryStore(
        lambda timeouts: inner, sleep=lambda seconds: None, alert=alerts.append
    )
    sources = _sources_covering_all_areas()
    repeated = _all_items(sources)[0]

    report = run_pipeline(
        CONFIG, SETTINGS, sources, FakeSummarizer(), NOW, tmp_path, history=store, run=RUN
    )

    assert report.published
    assert card_id(repeated) in _published_cards(tmp_path)  # sem comparação, nada sai
    assert any("comparação" in alert for alert in alerts)
    outcome = inner.outcome("run-1")
    assert outcome is not None and outcome.compared_with_history is False


def test_minimum_rule_is_unchanged(tmp_path: Path) -> None:
    sources = _sources_covering_all_areas()
    items = _all_items(sources)
    store = InMemoryHistoryStore([_ref_of(i) for i in items[5:]])  # sobram só 5 candidatos

    report = run_pipeline(
        CONFIG, SETTINGS, sources, FakeSummarizer(), NOW, tmp_path, history=store, run=RUN
    )

    assert report.cards == 5
    assert not report.published
    assert not (tmp_path / "latest.json").exists()
    outcome = store.outcome("run-1")
    assert outcome is not None
    assert (outcome.status, outcome.reason) == ("not_published", "below_minimum")
    assert outcome.compared_with_history is True
