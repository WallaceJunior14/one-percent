"""Conversão entre `ContentItem` e as linhas de `item_contents` e `observations`.

O conteúdo (o que a fonte entregou) é único por hash; popularidade e cobertura, que mudam a
cada execução, ficam na observação. Juntos, os dois reconstroem o item inteiro.
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import date
from typing import Any

from one_percent.domain.models import ContentItem, ContentKind

_CONTENT_FIELDS = (
    "source_id",
    "source_name",
    "source_weight",
    "kind",
    "area_id",
    "subarea_id",
    "title",
    "url",
    "summary",
    "venue",
    "is_preprint",
    "pdf_url",
)


def _fields(item: ContentItem) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(item, name) for name in _CONTENT_FIELDS}
    values["authors"] = list(item.authors)
    values["published_at"] = item.published_at
    return values


def content_hash(item: ContentItem) -> str:
    """Hash do que a fonte entregou, sem popularidade nem cobertura."""
    fields = _fields(item)
    fields["published_at"] = item.published_at.isoformat()
    encoded = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def content_values(item: ContentItem, item_id: int) -> dict[str, Any]:
    return {"item_id": item_id, "content_hash": content_hash(item), **_fields(item)}


def observation_values(
    item: ContentItem,
    run_id: int,
    content_id: int,
    decision: str,
    *,
    related_content_id: int | None = None,
    position: int | None = None,
    score: float | None = None,
    previous_date: date | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "content_id": content_id,
        "decision": decision,
        "related_content_id": related_content_id,
        "position": position,
        "score": score,
        "popularity": item.popularity,
        "coverage": item.coverage,
        "previous_date": previous_date,
    }


def item_from_rows(content: Mapping[str, Any], observation: Mapping[str, Any]) -> ContentItem:
    kind: ContentKind = content["kind"]
    return ContentItem(
        source_id=content["source_id"],
        source_name=content["source_name"],
        kind=kind,
        area_id=content["area_id"],
        subarea_id=content["subarea_id"],
        title=content["title"],
        url=content["url"],
        published_at=content["published_at"],
        summary=content["summary"],
        authors=tuple(content["authors"]),
        venue=content["venue"],
        is_preprint=content["is_preprint"],
        pdf_url=content["pdf_url"],
        popularity=observation["popularity"] or 0,
        source_weight=content["source_weight"],
        coverage=observation["coverage"],
    )
