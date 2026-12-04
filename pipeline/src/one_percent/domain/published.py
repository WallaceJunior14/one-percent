"""Remove os grupos cujo assunto já saiu em um card de dias anteriores (spec 003, H4)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from one_percent.domain.dedupe import DedupeGroup, similar_titles, title_tokens
from one_percent.domain.identity import card_id
from one_percent.domain.normalize import canonical_url


@dataclass(frozen=True)
class PublishedRef:
    """Um card já publicado, com o que a comparação precisa."""

    card_id: str
    url: str
    original_title: str
    """O título como a fonte o entregou; o do card foi reescrito em português."""
    subarea_id: str
    content_date: date


@dataclass(frozen=True)
class ExclusionResult:
    kept: list[DedupeGroup]
    removed: list[tuple[DedupeGroup, PublishedRef]]
    """Cada grupo removido com o card anterior mais recente que casou com ele."""


def exclude_published(
    groups: Sequence[DedupeGroup],
    published: Sequence[PublishedRef],
    today: date,
    window_days: int,
) -> ExclusionResult:
    """Tira o grupo inteiro se qualquer item dele casar com um card de `[hoje - janela, ontem]`.

    Casa por URL canônica ou `card_id`, ou por título semelhante na mesma subárea (mesma
    tokenização e mesmo limiar da deduplicação). `window_days` 0 desliga a comparação. O dia de
    hoje não conta, para que repetir a execução do dia não esvazie o feed.
    """
    if window_days <= 0:
        return ExclusionResult(list(groups), [])
    first = today - timedelta(days=window_days)
    refs = sorted(
        (ref for ref in published if first <= ref.content_date < today),
        key=lambda ref: ref.content_date,
        reverse=True,
    )
    prepared = [(ref, canonical_url(ref.url), title_tokens(ref.original_title)) for ref in refs]
    kept: list[DedupeGroup] = []
    removed: list[tuple[DedupeGroup, PublishedRef]] = []
    for group in groups:
        match = _first_match(group, prepared)
        if match is None:
            kept.append(group)
        else:
            removed.append((group, match))
    return ExclusionResult(kept, removed)


def _first_match(
    group: DedupeGroup, prepared: Sequence[tuple[PublishedRef, str, frozenset[str]]]
) -> PublishedRef | None:
    members = [(m, canonical_url(m.url), card_id(m), title_tokens(m.title)) for m in
               (group.original, *group.duplicates)]  # fmt: skip
    for ref, url, tokens in prepared:  # do dia mais recente para o mais antigo
        for member, member_url, member_id, member_tokens in members:
            if url == member_url or ref.card_id == member_id:
                return ref
            if member.subarea_id == ref.subarea_id and similar_titles(tokens, member_tokens):
                return ref
    return None
