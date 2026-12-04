"""Importa para o histórico os dias que o site ainda serve e o banco não tem (H2-3, RF-211).

Serve à ativação (os dias já publicados antes do banco) e à recuperação de dias perdidos quando
o banco estava fora do ar (RNF-207). O dia vem do site, já publicado, então entra confirmado.
Dias importados não têm resumo nem item de origem: esses dados nunca foram guardados.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from one_percent.contract import ContractViolationError, validate_daily_content
from one_percent.history.confirm import confirm_hash
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.records import (
    DayRecord,
    PublishedCardRecord,
    RunOutcome,
    RunStart,
)
from one_percent.history.site import SiteError, SiteReader

logger = logging.getLogger(__name__)

IMPORT_TRIGGER = "import-site"
IMPORT_REASON = "imported_from_site"


@dataclass(frozen=True)
class ImportReport:
    imported: tuple[date, ...] = ()
    already_recorded: tuple[date, ...] = ()
    missing: tuple[date, ...] = ()
    """Datas sem arquivo no site (404): normal para dias que nunca saíram ou já foram apagados."""
    invalid: tuple[date, ...] = ()
    failed: tuple[date, ...] = ()
    """Datas que não puderam ser lidas ou gravadas; a próxima execução tenta de novo."""


def import_site(
    store: PostgresHistoryStore,
    site: SiteReader,
    today: date,
    retention_days: int,
    *,
    pipeline_version: str,
) -> ImportReport:
    """Tenta cada data de `daily/` na janela de retenção e grava só os dias que faltam."""
    imported: list[date] = []
    recorded: list[date] = []
    missing: list[date] = []
    invalid: list[date] = []
    failed: list[date] = []
    for offset in range(retention_days, -1, -1):
        day_date = today - timedelta(days=offset)
        try:
            content = site.get(f"daily/{day_date.isoformat()}.json")
        except SiteError as error:
            logger.warning("%s", error)
            failed.append(day_date)
            continue
        if content is None:
            missing.append(day_date)
            continue
        record = _parse(content, day_date)
        if record is None:
            invalid.append(day_date)
            continue
        try:
            if confirm_hash(store, record.content_hash) != "unknown":
                recorded.append(day_date)
                continue
            store.finish_run(
                _start(day_date, record, pipeline_version),
                RunOutcome(status="generated", reason=IMPORT_REASON, day=record),
            )
            confirm_hash(store, record.content_hash)
        except Exception as error:
            # Só o tipo: a mensagem do driver pode citar o endereço do banco (RNF-205).
            logger.warning("dia %s não importado (%s)", day_date, type(error).__name__)
            failed.append(day_date)
            continue
        imported.append(day_date)
    return ImportReport(
        tuple(imported), tuple(recorded), tuple(missing), tuple(invalid), tuple(failed)
    )


def _start(day_date: date, record: DayRecord, pipeline_version: str) -> RunStart:
    return RunStart(
        external_id=f"{IMPORT_TRIGGER}-{day_date.isoformat()}-{record.content_hash[:16]}",
        trigger=IMPORT_TRIGGER,
        content_date=day_date,
        pipeline_version=pipeline_version,
        params={},
    )


def _parse(content: bytes, expected: date) -> DayRecord | None:
    try:
        text = content.decode("utf-8")
        day = json.loads(text)
        validate_daily_content(day)
    except (UnicodeDecodeError, ValueError, ContractViolationError):
        logger.warning("daily/%s.json não é um dia válido; ignorado", expected.isoformat())
        return None
    if day["date"] != expected.isoformat():
        logger.warning("daily/%s.json é do dia %s; ignorado", expected.isoformat(), day["date"])
        return None
    cards = tuple(_card(position, card) for position, card in enumerate(day["cards"], start=1))
    record = DayRecord.from_rendered(day, text, cards)
    assert record.content_hash == hashlib.sha256(content).hexdigest()  # noqa: S101
    return record


def _card(position: int, card: dict[str, Any]) -> PublishedCardRecord:
    return PublishedCardRecord(
        card_id=card["id"],
        position=position,
        url=card["url"],
        title=card["title"],
        original_title=card.get("originalTitle"),
        summary=card["summary"],
        area_id=card["areaId"],
        subarea_id=card["subareaId"],
        kind=card["type"],
    )
