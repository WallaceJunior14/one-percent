"""Comandos de consulta do mantenedor (`history cost`, `sources`, `ops`, `search`, `export`).

Só leitura: funcionam com `history_reader`. Cada um aceita `--json`.
"""

import argparse
import json
import sys
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.exc import ProgrammingError

from one_percent.config.settings import load_settings
from one_percent.history.budget import MonthCost, month_cost
from one_percent.history.export import export_all, export_table, table_names
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import DayVersion, day_versions, operation_by_day, source_health
from one_percent.history.reviews import (
    DEFAULT_SAMPLE_SIZE,
    record_review,
    review_rates,
    sample_cards,
)
from one_percent.history.schema import DECISIONS, REVIEW_VERDICTS, metadata
from one_percent.history.search import DEFAULT_LIMIT, SearchFilters, search_history
from one_percent.publishing.day import local_date

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

Handler = Callable[[argparse.Namespace, PostgresHistoryStore, Mapping[str, str]], int]


def _month(text: str) -> date:
    return datetime.strptime(text, "%Y-%m").date()


def _local_today() -> date:
    return local_date(datetime.now().astimezone(), load_settings().content.zone)


def add_report_parsers(sub: Any) -> None:
    cost = sub.add_parser("cost", help="custo do mês, com projeção, contra o orçamento")
    cost.add_argument("--month", type=_month, help="AAAA-MM (padrão: o mês de hoje)")
    cost.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)
    cost.add_argument("--json", action="store_true")

    sources = sub.add_parser("sources", help="falhas por fonte e há quantos dias seguidos")
    sources.add_argument("--days", type=int, default=30, help="janela em dias (padrão: 30)")
    sources.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)
    sources.add_argument("--json", action="store_true")

    ops = sub.add_parser("ops", help="resumo da operação, por dia")
    ops.add_argument("--from", dest="first", type=date.fromisoformat, help="AAAA-MM-DD")
    ops.add_argument("--to", dest="last", type=date.fromisoformat, help="AAAA-MM-DD (padrão: hoje)")
    ops.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)
    ops.add_argument("--json", action="store_true")

    versions = sub.add_parser("versions", help="as versões de um dia, lado a lado, com o custo")
    versions.add_argument("date", type=date.fromisoformat, help="AAAA-MM-DD")
    versions.add_argument("--json", action="store_true")

    sample = sub.add_parser(
        "sample", help="amostra variada de cards da semana, ainda sem avaliação"
    )
    sample.add_argument("--week", type=date.fromisoformat, help="um dia da semana (padrão: hoje)")
    sample.add_argument("--size", type=int, default=DEFAULT_SAMPLE_SIZE)
    sample.add_argument("--json", action="store_true")

    review = sub.add_parser(
        "review",
        help="grava a avaliação de um card (precisa de `history_writer`) ou mostra a taxa",
    )
    review.add_argument("card", nargs="?", type=int, help="id do card (veja `history sample`)")
    review.add_argument("--verdict", choices=REVIEW_VERDICTS)
    review.add_argument("--note", help="o problema encontrado, por exemplo")
    review.add_argument(
        "--report", action="store_true", help="taxa de imprecisão por semana e modelo"
    )
    review.add_argument("--from", dest="since", type=date.fromisoformat, help="AAAA-MM-DD")
    review.add_argument("--to", dest="until", type=date.fromisoformat, help="AAAA-MM-DD")
    review.add_argument("--json", action="store_true")

    search = sub.add_parser("search", help="busca cards publicados e itens coletados")
    search.add_argument("term", nargs="?", help="texto no título ou no resumo (opcional)")
    search.add_argument("--from", dest="since", type=date.fromisoformat, help="AAAA-MM-DD")
    search.add_argument("--to", dest="until", type=date.fromisoformat, help="AAAA-MM-DD")
    search.add_argument("--area")
    search.add_argument("--subarea")
    search.add_argument("--source", help="id da fonte")
    search.add_argument("--type", dest="item_type", choices=["news", "paper"])
    search.add_argument("--decision", choices=DECISIONS, help="`card` ou o motivo do descarte")
    search.add_argument("--status", choices=["published", "discarded"])
    search.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    search.add_argument("--json", action="store_true")

    export = sub.add_parser(
        "export", help="exporta o histórico em JSON Lines, uma saída por tabela"
    )
    export.add_argument("--out", type=Path, help="pasta onde gravar um <tabela>.jsonl por tabela")
    export.add_argument("--table", choices=table_names(), help="uma tabela, na saída padrão")
    export.add_argument("--json", action="store_true", help="com --out, imprime o resumo em JSON")


def _cost_payload(month: MonthCost) -> dict[str, Any]:
    return {
        "month": month.month.strftime("%Y-%m"),
        "spent_usd": month.spent_usd,
        "budget_usd": month.budget_usd,
        "input_tokens": month.input_tokens,
        "output_tokens": month.output_tokens,
        "runs": month.runs,
        "unknown_cost_runs": month.unknown_cost_runs,
        "days_with_runs": month.days_with_runs,
        "days_remaining": month.days_remaining,
        "projected_usd": month.projected_usd,
        "projection": "history" if month.projected_usd is not None else "insufficient_history",
    }


def _cost(args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]) -> int:
    today = args.today or _local_today()
    month = month_cost(store, args.month or today, today, load_settings().budget)
    payload = _cost_payload(month)
    if args.json:
        print(json.dumps(payload))
        return EXIT_OK
    print(
        f"{payload['month']}: US$ {month.spent_usd:.4f} de US$ {month.budget_usd:.2f} "
        f"em {month.runs} execuções ({month.input_tokens} tokens de entrada, "
        f"{month.output_tokens} de saída)"
    )
    if month.projected_usd is None:
        print("projeção: histórico insuficiente no mês")
    else:
        print(f"projeção do mês: US$ {month.projected_usd:.2f}")
    if month.unknown_cost_runs:
        print(f"{month.unknown_cost_runs} execuções com custo desconhecido ficaram fora da soma")
    return EXIT_OK


def _json_default(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def _dump(payload: Any) -> str:
    return json.dumps(payload, default=_json_default, ensure_ascii=False)


def _sources(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    since = (args.today or _local_today()) - timedelta(days=args.days)
    health = source_health(store, since)
    if args.json:
        print(_dump({"since": since, "sources": [asdict(entry) for entry in health]}))
        return EXIT_OK
    if not health:
        print(f"nenhuma falha de fonte desde {since.isoformat()}")
    for entry in health:
        print(
            f"{printable(entry.source_id)}: {entry.total_failures} falhas "
            f"desde {since.isoformat()}; "
            f"{entry.consecutive_days} dias seguidos"
        )
        for failure in entry.failures[:5]:
            print(
                f"  {failure.content_date.isoformat()} {failure.external_id}: "
                f"{printable(failure.reason)} ({failure.attempts} tentativas)"
            )
    return EXIT_OK


def _ops(args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]) -> int:
    last = args.last or args.today or _local_today()
    first = args.first or last - timedelta(days=6)
    summary = operation_by_day(store, first, last)
    if args.json:
        print(_dump({"first": first, "last": last, "days": [asdict(day) for day in summary]}))
        return EXIT_OK
    for day in summary:
        print(
            f"{day.content_date.isoformat()} {day.status} ({day.runs} execuções): "
            f"coletados {sum(day.collected_by_source.values())}, "
            f"descartes {day.discarded_by_reason}, cards {day.cards_by_area}, "
            f"encurtados {day.shortened}, alertas {len(day.alerts)}"
        )
    return EXIT_OK


CELL_WIDTH = 42


def printable(text: str) -> str:
    """Troca caracteres de controle (ANSI, quebras de linha, bidi) por `?` antes de imprimir.

    Títulos, URLs e motivos vêm de fontes de terceiros: no terminal, uma sequência de escape
    poderia reescrever o que o mantenedor está lendo (SEC-013). O `--json` já escapa tudo.
    """
    return "".join("?" if unicodedata.category(char).startswith("C") else char for char in text)


def _cell(text: str) -> str:
    return text[: CELL_WIDTH - 1] + "…" if len(text) > CELL_WIDTH else text.ljust(CELL_WIDTH)


def _version_columns(version: DayVersion) -> list[str]:
    cost = "custo desconhecido" if version.cost_usd is None else f"US$ {version.cost_usd:.4f}"
    origin = f" (de {version.origin_external_id})" if version.origin_external_id else ""
    header = [
        f"{version.external_id}{origin}",
        f"{version.trigger}, {version.status}, {'publicada' if version.confirmed else 'rascunho'}",
        f"modelo {version.model or '-'}, {cost}, {len(version.cards)} cards",
    ]
    return [
        *header,
        "-" * CELL_WIDTH,
        *(f"{c.position}. [{c.area_id}] {printable(c.title)}" for c in version.cards),
    ]


def _versions(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    versions = day_versions(store, args.date)
    if args.json:
        print(_dump({"date": args.date, "versions": [asdict(v) for v in versions]}))
        return EXIT_OK if versions else EXIT_FAILED
    if not versions:
        print(f"nenhuma versão do dia {args.date.isoformat()}.", file=sys.stderr)
        return EXIT_FAILED
    columns = [_version_columns(version) for version in versions]
    for row in range(max(len(column) for column in columns)):
        cells = (_cell(column[row] if row < len(column) else "") for column in columns)
        print(" | ".join(cells).rstrip())
    return EXIT_OK


def _sample(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    cards = sample_cards(store, args.week or _local_today(), args.size)
    if args.json:
        print(_dump({"cards": [asdict(card) for card in cards]}))
        return EXIT_OK
    for card in cards:
        print(
            f"{card.id}	{card.content_date.isoformat()} {card.area_id}/{card.kind} "
            f"[{card.model}] {printable(card.title)} <{printable(card.url)}>"
        )
    if not cards:
        print("nenhum card sem avaliação nessa semana")
    return EXIT_OK


def _review(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    if args.report:
        return _review_report(args, store)
    if args.card is None or args.verdict is None:
        print("informe o id do card e --verdict, ou use --report.", file=sys.stderr)
        return EXIT_USAGE
    try:
        record = record_review(store, args.card, args.verdict, args.note)
    except LookupError as error:
        print(str(error), file=sys.stderr)
        return EXIT_FAILED
    except ProgrammingError:
        print(
            "sem permissão para gravar: use a credencial `history_writer` em HISTORY_DATABASE_URL.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    if args.json:
        print(_dump(asdict(record)))
    else:
        print(
            f"card {record.card_id} ({record.content_date.isoformat()}, modelo {record.model}): "
            f"{record.verdict}"
        )
    return EXIT_OK


def _review_report(args: argparse.Namespace, store: PostgresHistoryStore) -> int:
    rows = review_rates(store, args.since, args.until)
    if args.json:
        payload = [{**asdict(row), "rate": row.rate} for row in rows]
        print(_dump({"weeks": payload}))
        return EXIT_OK
    for row in rows:
        print(
            f"semana de {row.week_start.isoformat()} [{row.model}]: {row.inaccurate} imprecisos "
            f"em {row.reviewed} ({row.rate:.0%})"
        )
    if not rows:
        print("nenhuma avaliação registrada")
    return EXIT_OK


def _search(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    filters = SearchFilters(
        since=args.since,
        until=args.until,
        area=args.area,
        subarea=args.subarea,
        source=args.source,
        item_type=args.item_type,
        decision=args.decision,
        status=args.status,
    )
    hits = search_history(store, args.term, filters, args.limit)
    if args.json:
        print(_dump({"results": [asdict(hit) for hit in hits]}))
        return EXIT_OK
    for hit in hits:
        print(
            f"{hit.content_date.isoformat()} [{hit.origin}/{hit.decision}] "
            f"{hit.area_id}/{hit.subarea_id} {printable(hit.source_id or '-')}: "
            f"{printable(hit.title)} <{printable(hit.url)}>"
        )
    if not hits:
        print("nenhum resultado")
    return EXIT_OK


def _export(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    if args.table:
        export_table(store, metadata.tables[args.table], sys.stdout)
        return EXIT_OK
    if not args.out:
        print("informe --out PASTA ou --table TABELA.", file=sys.stderr)
        return EXIT_USAGE
    counts = export_all(store, args.out)
    if args.json:
        print(json.dumps({"out": str(args.out), "tables": counts}))
    else:
        for name, count in counts.items():
            print(f"{name}.jsonl: {count} registros")
    return EXIT_OK


REPORT_COMMANDS: dict[str, Handler] = {
    "cost": _cost,
    "sources": _sources,
    "ops": _ops,
    "versions": _versions,
    "sample": _sample,
    "review": _review,
    "search": _search,
    "export": _export,
}
