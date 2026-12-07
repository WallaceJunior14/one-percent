"""Comandos de consulta do mantenedor (`history cost`, `sources`, `ops`, `search`, `export`).

Só leitura: funcionam com `history_reader`. Cada um aceita `--json`.
"""

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from one_percent.config.settings import load_settings
from one_percent.history.budget import MonthCost, month_cost
from one_percent.history.export import export_all, export_table, table_names
from one_percent.history.postgres import PostgresHistoryStore
from one_percent.history.queries import operation_by_day, source_health
from one_percent.history.schema import DECISIONS, metadata
from one_percent.history.search import DEFAULT_LIMIT, SearchFilters, search_history
from one_percent.publishing.day import local_date

EXIT_OK = 0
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
            f"{entry.source_id}: {entry.total_failures} falhas desde {since.isoformat()}; "
            f"{entry.consecutive_days} dias seguidos"
        )
        for failure in entry.failures[:5]:
            print(
                f"  {failure.content_date.isoformat()} {failure.external_id}: "
                f"{failure.reason} ({failure.attempts} tentativas)"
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
            f"{hit.area_id}/{hit.subarea_id} {hit.source_id or '-'}: {hit.title} <{hit.url}>"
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
    "search": _search,
    "export": _export,
}
