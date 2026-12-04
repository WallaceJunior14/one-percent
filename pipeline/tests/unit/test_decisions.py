from collections.abc import Sequence
from dataclasses import replace

from one_percent.config import load_config
from one_percent.config.settings import PipelineSettings
from one_percent.domain.decisions import ItemDecision
from one_percent.domain.identity import card_id
from one_percent.domain.models import ContentItem
from one_percent.pipeline import process_stage
from one_percent.summarizer import SummaryAttempt, SummaryBatch
from one_percent.summarizer.fake import FakeSummarizer
from tests.factories import NOW, make_item

CONFIG = load_config()
SETTINGS = PipelineSettings()


def _decisions(
    items: Sequence[ContentItem], summarizer: FakeSummarizer | None = None
) -> list[ItemDecision]:
    result = process_stage(CONFIG, SETTINGS, items, summarizer or FakeSummarizer(), NOW)
    return list(result.decisions)


def _by_decision(decisions: Sequence[ItemDecision]) -> dict[str, list[ItemDecision]]:
    grouped: dict[str, list[ItemDecision]] = {}
    for decision in decisions:
        grouped.setdefault(decision.decision, []).append(decision)
    return grouped


def test_every_collected_item_has_exactly_one_decision() -> None:
    in_window = [make_item(subarea_id="tech.ai", hours_ago=h) for h in range(1, 12)]
    old = make_item(hours_ago=5000)
    twin = replace(in_window[0], source_id="outra", source_weight=0.5)
    items = [*in_window, old, twin]

    decisions = _decisions(items)

    assert len(decisions) == len(items)
    assert sorted(d.item.url for d in decisions) == sorted(item.url for item in items)
    grouped = _by_decision(decisions)
    assert [d.item for d in grouped["out_of_window"]] == [old]
    assert len(grouped["duplicate"]) == 1
    assert len(grouped["below_rank"]) == 3  # 11 distintos, 8 vagas por subárea
    assert len(grouped["card"]) == 8
    assert all(d.position and d.score is not None for d in grouped["card"])


def test_duplicate_points_to_kept_item() -> None:
    heavy = make_item(title="Empresa lança chip de IA para celulares", source_weight=1.2)
    light = make_item(title="Empresa lança chip de IA para celulares", source_weight=0.8)

    grouped = _by_decision(_decisions([light, heavy]))

    [duplicate] = grouped["duplicate"]
    assert duplicate.item.url == light.url
    assert duplicate.related is not None
    assert duplicate.related.url == heavy.url
    assert [d.item.url for d in grouped["card"]] == [heavy.url]


class _ScriptedSummarizer(FakeSummarizer):
    """Devolve o que cada item merece: sem resumo, resumo inválido, cortado pelo limite."""

    def __init__(self, items: Sequence[ContentItem]) -> None:
        super().__init__()
        self.cut, self.missing, self.invalid, self.bad_quiz = (card_id(i) for i in items[:4])

    def summarize(self, items: Sequence[ContentItem]) -> SummaryBatch:
        batch = super().summarize(items)
        summaries = {
            key: value
            for key, value in batch.summaries.items()
            if key not in {self.cut, self.missing, self.invalid}
        }
        # Alternativas repetidas: o card é descartado depois do resumo.
        broken = summaries[self.bad_quiz]
        summaries[self.bad_quiz] = broken.model_copy(
            update={"quiz": broken.quiz.model_copy(update={"distractors": ("A", "A", "A")})}
        )
        attempts = (
            SummaryAttempt(self.missing, "errored"),
            SummaryAttempt(self.invalid, "succeeded", "{}", errors=("title (missing)",)),
        )
        return SummaryBatch(summaries, attempts=attempts, skipped=(self.cut,))


def test_selected_items_that_do_not_become_cards_say_why() -> None:
    items = [make_item(subarea_id=f"tech.{s}") for s in ("ai", "security", "hardware", "software")]
    items += [make_item(subarea_id="tech.ai") for _ in range(2)]

    decisions = _decisions(items, _ScriptedSummarizer(items))

    outcome = {card_id(d.item): d.decision for d in decisions}
    scripted = _ScriptedSummarizer(items)
    assert outcome[scripted.cut] == "over_item_limit"
    assert outcome[scripted.missing] == "no_summary"
    assert outcome[scripted.invalid] == "invalid_summary"
    assert outcome[scripted.bad_quiz] == "invalid_card"
    assert len(decisions) == len(items)
