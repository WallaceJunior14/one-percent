"""Deduplicação de itens que tratam do mesmo assunto."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from one_percent.domain.models import ContentItem
from one_percent.domain.normalize import canonical_url

TITLE_SIMILARITY_THRESHOLD = 0.6

_WORD = re.compile(r"\w+")
MIN_TOKEN_LENGTH = 3
# Palavras menores que MIN_TOKEN_LENGTH já são descartadas; aqui ficam as demais.
_STOPWORDS = frozenset(
    {
        "das", "dos", "nos", "nas", "uma", "uns", "umas", "para", "por", "com", "sem",
        "sobre", "que", "aos", "pela", "pelo", "pelas", "pelos", "mais", "menos", "ser",
        "foi", "sao", "the", "and", "for", "with", "from", "are", "was", "new",
    }
)  # fmt: skip


def title_tokens(title: str) -> frozenset[str]:
    ascii_title = (
        unicodedata.normalize("NFKD", title.lower()).encode("ascii", "ignore").decode("ascii")
    )
    return frozenset(
        word
        for word in _WORD.findall(ascii_title)
        if len(word) >= MIN_TOKEN_LENGTH and word not in _STOPWORDS and not word.isdigit()
    )


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similar_titles(a: frozenset[str], b: frozenset[str]) -> bool:
    """Títulos (já em tokens) do mesmo assunto, pelo limiar usado em toda comparação."""
    return _jaccard(a, b) >= TITLE_SIMILARITY_THRESHOLD


@dataclass
class _Cluster:
    representative: ContentItem
    tokens: frozenset[str]
    urls: set[str] = field(default_factory=set)
    duplicates: list[ContentItem] = field(default_factory=list)

    def matches(self, item: ContentItem, url: str, tokens: frozenset[str]) -> bool:
        if item.subarea_id != self.representative.subarea_id:
            return False
        return url in self.urls or similar_titles(tokens, self.tokens)


@dataclass(frozen=True)
class DedupeGroup:
    """Itens do mesmo assunto. `kept` é o escolhido (com a cobertura preenchida)."""

    kept: ContentItem
    original: ContentItem
    """O item escolhido como veio da coleta, para ligar os duplicados a ele."""
    duplicates: tuple[ContentItem, ...]


def dedupe_groups(items: Sequence[ContentItem]) -> list[DedupeGroup]:
    """Agrupa itens do mesmo assunto, mantém o da fonte de maior peso e registra a cobertura.

    A comparação por título só ocorre dentro da mesma subárea, para não fundir assuntos
    diferentes que compartilham palavras genéricas.
    """
    ordered = sorted(items, key=lambda item: (-item.source_weight, canonical_url(item.url)))
    clusters: list[_Cluster] = []
    for item in ordered:
        url = canonical_url(item.url)
        tokens = title_tokens(item.title)
        cluster = next((c for c in clusters if c.matches(item, url, tokens)), None)
        if cluster is None:
            clusters.append(_Cluster(representative=item, tokens=tokens, urls={url}))
        else:
            cluster.urls.add(url)
            cluster.duplicates.append(item)
    return [
        DedupeGroup(
            kept=replace(c.representative, coverage=len(c.urls)),
            original=c.representative,
            duplicates=tuple(c.duplicates),
        )
        for c in clusters
    ]


def dedupe(items: Sequence[ContentItem]) -> list[ContentItem]:
    return [group.kept for group in dedupe_groups(items)]
