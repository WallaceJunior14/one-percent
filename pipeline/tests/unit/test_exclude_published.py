from datetime import date

from one_percent.domain.dedupe import dedupe_groups
from one_percent.domain.identity import card_id
from one_percent.domain.published import PublishedRef, exclude_published
from tests.factories import make_item

TODAY = date(2026, 11, 10)
YESTERDAY = date(2026, 11, 9)


def _ref(
    *,
    url: str = "https://elsewhere.example/other",
    title: str = "Nada a ver com o resto",
    subarea_id: str = "tech.ai",
    content_date: date = YESTERDAY,
    card_id_: str | None = None,
) -> PublishedRef:
    return PublishedRef(
        card_id=card_id_ or "c_unrelated",
        url=url,
        original_title=title,
        subarea_id=subarea_id,
        content_date=content_date,
    )


def test_drops_same_url() -> None:
    item = make_item(title="Lançamento do modelo Alfa")
    groups = dedupe_groups([item])

    result = exclude_published(groups, [_ref(url=item.url)], TODAY, 7)

    assert result.kept == []
    assert [(g.kept, ref.content_date) for g, ref in result.removed] == [
        (groups[0].kept, YESTERDAY)
    ]


def test_drops_same_card_id() -> None:
    item = make_item(title="Lançamento do modelo Alfa")

    result = exclude_published(dedupe_groups([item]), [_ref(card_id_=card_id(item))], TODAY, 7)

    assert result.kept == []


def test_drops_similar_original_title_in_same_subarea() -> None:
    item = make_item(title="OpenAI launches new reasoning model for developers")
    published = _ref(title="OpenAI launches reasoning model for developers today")

    result = exclude_published(dedupe_groups([item]), [published], TODAY, 7)

    assert result.kept == []


def test_keeps_similar_title_from_another_subarea() -> None:
    item = make_item(title="OpenAI launches new reasoning model for developers")
    published = _ref(title="OpenAI launches reasoning model for developers", subarea_id="tech.web")

    result = exclude_published(dedupe_groups([item]), [published], TODAY, 7)

    assert len(result.kept) == 1


def test_drops_group_when_any_member_was_published() -> None:
    kept = make_item(title="Quantum chip reaches record stability", source_weight=2.0)
    duplicate = make_item(title="Quantum chip reaches record stability", source_weight=1.0)
    groups = dedupe_groups([kept, duplicate])
    assert len(groups) == 1 and len(groups[0].duplicates) == 1

    result = exclude_published(groups, [_ref(url=duplicate.url)], TODAY, 7)

    assert result.kept == []


def test_keeps_unrelated_groups() -> None:
    first = make_item(title="Assunto totalmente diferente sobre bananas")
    second = make_item(title="Outro tema sem relação alguma com cometas")
    groups = dedupe_groups([first, second])

    result = exclude_published(groups, [_ref(url=first.url)], TODAY, 7)

    assert [g.original for g in result.kept] == [second]


def test_zero_window_disables_comparison() -> None:
    item = make_item(title="Lançamento do modelo Alfa")
    groups = dedupe_groups([item])

    result = exclude_published(groups, [_ref(url=item.url)], TODAY, 0)

    assert result.kept == groups
    assert result.removed == []


def test_ignores_cards_outside_the_window_and_from_today() -> None:
    item = make_item(title="Lançamento do modelo Alfa")
    groups = dedupe_groups([item])
    too_old = _ref(url=item.url, content_date=date(2026, 11, 2))  # 8 dias antes
    same_day = _ref(url=item.url, content_date=TODAY)

    result = exclude_published(groups, [too_old, same_day], TODAY, 7)

    assert result.kept == groups


def test_includes_the_oldest_day_of_the_window() -> None:
    item = make_item(title="Lançamento do modelo Alfa")
    oldest = _ref(url=item.url, content_date=date(2026, 11, 3))  # 7 dias antes

    result = exclude_published(dedupe_groups([item]), [oldest], TODAY, 7)

    assert result.kept == []


def test_reports_the_most_recent_matching_day() -> None:
    item = make_item(title="Lançamento do modelo Alfa")
    older = _ref(url=item.url, content_date=date(2026, 11, 5))
    newer = _ref(url=item.url, content_date=YESTERDAY)

    result = exclude_published(dedupe_groups([item]), [older, newer], TODAY, 7)

    assert result.removed[0][1].content_date == YESTERDAY
