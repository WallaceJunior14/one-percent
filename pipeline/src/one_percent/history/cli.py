"""Comandos `history` do mantenedor: `python -m one_percent history <comando>`.

Falham sem imprimir o endereço do banco: de um erro do driver, só o tipo é mostrado (RNF-205).
"""

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from one_percent.config.settings import SettingsError, load_settings
from one_percent.history.alerts import Alert, collect_alerts, format_warning
from one_percent.history.confirm import LatestStatus, Waiting, confirm_latest
from one_percent.history.postgres import HistorySchemaError, PostgresHistoryStore
from one_percent.history.provision import add_provision_parser, run_provision
from one_percent.history.queries import published_day
from one_percent.history.report_commands import REPORT_COMMANDS, add_report_parsers
from one_percent.history.retention import purge_expired
from one_percent.history.site import DEFAULT_SITE_URL, SiteClient, SiteReader, read_latest
from one_percent.history.site_import import import_site
from one_percent.publishing.day import local_date

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
DATABASE_VARIABLE = "HISTORY_DATABASE_URL"
SITE_VARIABLE = "HISTORY_SITE_URL"
CONFIRMED_STATUSES = frozenset({"confirmed", "already_confirmed", "unknown"})
"""`unknown`: o site serve um dia que o banco não tem; o `import-site` cuida dele."""


def make_site_client(url: str) -> SiteReader:
    return SiteClient(url)


def add_history_parser(commands: Any) -> None:
    history = commands.add_parser("history", help="comandos do histórico de publicações")
    sub = history.add_subparsers(dest="history_command", required=True)

    confirm = sub.add_parser("confirm", help="marca como publicado o dia que o site serve")
    _site_option(confirm)
    confirm.add_argument("--json", action="store_true")
    confirm.add_argument(
        "--wait-seconds",
        type=int,
        default=int(Waiting().timeout_seconds),
        help="quanto esperar o site (GitHub Pages) servir o dia gravado (padrão: 300)",
    )

    importer = sub.add_parser("import-site", help="importa os dias que o site ainda serve")
    _site_option(importer)
    importer.add_argument("--json", action="store_true")
    importer.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)

    day = sub.add_parser("day", help="imprime o JSON de um dia, como foi publicado")
    day.add_argument("date", type=date.fromisoformat, help="AAAA-MM-DD")

    alerts = sub.add_parser(
        "alerts", help="avisa quando o banco chega perto da cota ou uma fonte falha dias seguidos"
    )
    alerts.add_argument("--json", action="store_true")

    purge = sub.add_parser(
        "purge",
        help="apaga o dado bruto vencido (`history.raw_retention_days`); só o dono do banco",
    )
    purge.add_argument("--json", action="store_true")

    add_report_parsers(sub)
    add_provision_parser(sub)


def _site_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--site-url",
        help=f"endereço do site público (padrão: ${SITE_VARIABLE} ou o do app)",
    )


def run_history(args: argparse.Namespace, environ: Mapping[str, str] | None = None) -> int:
    environ = os.environ if environ is None else environ
    if args.history_command == "provision":
        return run_provision(args, environ)
    url = environ.get(DATABASE_VARIABLE)
    if not url:
        print(f"{DATABASE_VARIABLE} não está definida.", file=sys.stderr)
        return EXIT_USAGE
    try:
        return _COMMANDS[args.history_command](args, PostgresHistoryStore(url), environ)
    except (HistorySchemaError, SettingsError) as error:
        # Mensagens nossas, sem endereço nem credencial: dizem o que o mantenedor precisa fazer.
        print(f"o comando falhou: {error}", file=sys.stderr)
        return EXIT_FAILED
    except Exception as error:
        # A mensagem do driver pode citar host e usuário do banco (RNF-205): só o tipo sai.
        print(f"o comando falhou ({type(error).__name__}).", file=sys.stderr)
        return EXIT_FAILED


def confirm_with(
    store: PostgresHistoryStore, site: SiteReader, wait_seconds: float
) -> LatestStatus:
    waiting = Waiting(timeout_seconds=wait_seconds)
    return confirm_latest(store, lambda: read_latest(site), waiting)


def _site(args: argparse.Namespace, environ: Mapping[str, str]) -> SiteReader:
    return make_site_client(args.site_url or environ.get(SITE_VARIABLE) or DEFAULT_SITE_URL)


def _confirm(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    status = confirm_with(store, _site(args, environ), args.wait_seconds)
    if args.json:
        print(json.dumps({"status": status}))
    else:
        print(_CONFIRM_MESSAGES[status])
    return EXIT_OK if status in CONFIRMED_STATUSES else EXIT_FAILED


_CONFIRM_MESSAGES: dict[str, str] = {
    "confirmed": "dia confirmado como publicado",
    "already_confirmed": "o dia que o site serve já estava confirmado",
    "unknown": "o site serve um dia que o banco não tem (o import-site recupera)",
    "timeout": "o site não passou a servir o dia gravado a tempo; a próxima execução confirma",
    "unavailable": "não foi possível ler o latest.json do site",
}


def _import(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    from one_percent.cli import pipeline_version

    settings = load_settings().content
    today = args.today or local_date(datetime.now().astimezone(), settings.zone)
    report = import_site(
        store,
        _site(args, environ),
        today,
        settings.retention_days,
        pipeline_version=pipeline_version(),
    )
    if args.json:
        print(json.dumps({k: [d.isoformat() for d in v] for k, v in vars(report).items()}))
    else:
        print(
            f"importados: {len(report.imported)}; já gravados: {len(report.already_recorded)}; "
            f"sem arquivo: {len(report.missing)}; inválidos: {len(report.invalid)}; "
            f"com falha: {len(report.failed)}"
        )
    return EXIT_FAILED if report.failed else EXIT_OK


def _day(args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]) -> int:
    content = published_day(store, args.date)
    if content is None:
        print(f"nenhuma versão confirmada do dia {args.date.isoformat()}.", file=sys.stderr)
        return EXIT_FAILED
    # Bytes, sem quebra de linha extra: a saída é idêntica ao arquivo publicado.
    sys.stdout.buffer.write(content.encode("utf-8"))
    sys.stdout.buffer.flush()
    return EXIT_OK


def _alerts(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    """Nunca falha: se não conseguir verificar, isso também vira um aviso."""
    try:
        alerts = collect_alerts(store, load_settings().history)
    except Exception as error:
        logger.warning("alertas do histórico indisponíveis (%s)", type(error).__name__)
        alerts = [Alert("unavailable", "Não foi possível verificar os alertas do histórico.")]
    if args.json:
        print(json.dumps({"alerts": [{"kind": a.kind, "message": a.message} for a in alerts]}))
    else:
        for alert in alerts:
            print(format_warning(alert))
    return EXIT_OK


def _purge(
    args: argparse.Namespace, store: PostgresHistoryStore, environ: Mapping[str, str]
) -> int:
    days = load_settings().history.raw_retention_days
    report = purge_expired(store, days)
    deleted = {
        "observations": report.observations,
        "summaries": report.summaries,
        "item_contents": report.item_contents,
    }
    if args.json:
        print(json.dumps({"retention_days": days, "deleted": deleted}))
    else:
        print(f"dados brutos com mais de {days} dias apagados: {deleted}")
    return EXIT_OK


_COMMANDS: dict[
    str, Callable[[argparse.Namespace, PostgresHistoryStore, Mapping[str, str]], int]
] = {
    "confirm": _confirm,
    "import-site": _import,
    "day": _day,
    "purge": _purge,
    "alerts": _alerts,
    **REPORT_COMMANDS,
}
