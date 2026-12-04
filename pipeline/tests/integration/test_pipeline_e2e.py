import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from one_percent import cli
from one_percent.config import load_config
from one_percent.config.settings import ContentSettings, PipelineSettings
from one_percent.contract import validate_daily_content
from one_percent.domain.models import ContentItem
from one_percent.pipeline import run_pipeline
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
