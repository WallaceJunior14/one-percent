"""Linha de comando: `python -m one_percent run --help`."""

import argparse
import json
import logging
import os
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anthropic
import httpx

from one_percent import __version__
from one_percent.config import load_config
from one_percent.config.settings import (
    DEFAULT_SETTINGS_PATH,
    ContentSettings,
    PipelineSettings,
    SettingsError,
    load_settings,
)
from one_percent.contract import ContractViolationError
from one_percent.history.budget import month_projection
from one_percent.history.cli import add_history_parser, run_history
from one_percent.history.guard import GuardedHistoryStore
from one_percent.history.postgres import PostgresHistoryStore, StoreTimeouts
from one_percent.history.records import RunOutcome, RunStart, describe_failure
from one_percent.history.store import HistoryStore, NullHistoryStore
from one_percent.history.stored_run import StoredRunError, load_stored_day, load_stored_items
from one_percent.pipeline import run_pipeline
from one_percent.publishing.day import local_date
from one_percent.reprocess import reprocess_stored
from one_percent.republish import PastDayError, republish_day
from one_percent.sources.arxiv import MIN_INTERVAL_SECONDS
from one_percent.sources.collect import build_sources
from one_percent.summarizer import Summarizer, SummarizerError
from one_percent.summarizer.anthropic import AnthropicSummarizer
from one_percent.summarizer.fake import FakeSummarizer

logger = logging.getLogger(__name__)

EXIT_PUBLISHED = 0
EXIT_NOT_PUBLISHED = 1
"""Falha que pode se resolver sozinha: vale tentar de novo."""
EXIT_PERMANENT_ERROR = 2
"""Falha de configuração, conta ou contrato: repetir não adianta."""

PERMANENT_STATUS_CODES = frozenset({400, 401, 403, 404})


def make_http_client() -> httpx.Client:
    return httpx.Client()


def make_arxiv_interval() -> float:
    return MIN_INTERVAL_SECONDS


def make_summarizer(args: argparse.Namespace, settings: PipelineSettings) -> Summarizer:
    if args.fake:
        return FakeSummarizer(settings.content.quiz.distractors)
    return AnthropicSummarizer(
        anthropic.Anthropic(),
        settings,
        max_items=args.limit,
        month_projection=make_month_projection(args, settings),
    )


def make_month_projection(
    args: argparse.Namespace, settings: PipelineSettings
) -> Callable[[float], float | None] | None:
    """Alerta de orçamento com o custo acumulado do mês; sem histórico configurado, None.

    Leitura curta (5 s para conectar, 15 s no total): se o banco não responde, o alerta usa a
    regra da spec 002.
    """
    url = os.environ.get("HISTORY_DATABASE_URL")
    if not url:
        return None
    now: datetime = args.now or datetime.now(UTC)
    today = local_date(now, settings.content.zone)

    def project(current_cost_usd: float) -> float:
        # O store nasce aqui, sob o `try` do alerta: um endereço malformado não derruba o dia.
        store = PostgresHistoryStore(url, StoreTimeouts(connect_seconds=5, total_seconds=15))
        return month_projection(store, today, settings.budget)(current_cost_usd)

    return project


def make_history_store(args: argparse.Namespace) -> HistoryStore:
    """Postgres só com `HISTORY_DATABASE_URL`; sem ela, ou com `--fake`, nada é gravado."""
    url = os.environ.get("HISTORY_DATABASE_URL")
    if args.fake or not url:
        return NullHistoryStore()
    return GuardedHistoryStore(lambda timeouts: PostgresHistoryStore(url, timeouts))


def new_external_id() -> str:
    """Id da execução, gerado uma vez por processo e reusado em todas as tentativas de gravar.

    O workflow roda o comando até 2 vezes no mesmo job, com o mesmo `GITHUB_RUN_ID` e a mesma
    tentativa do workflow; o sufixo aleatório separa os processos.
    """
    suffix = uuid.uuid4().hex[:12]
    run_id = os.environ.get("GITHUB_RUN_ID")
    if run_id:
        return f"gh-{run_id}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}-{suffix}"
    return f"local-{suffix}"


def pipeline_version() -> str:
    sha = os.environ.get("GITHUB_SHA")
    return f"{__version__}+{sha[:12]}" if sha else __version__


def _run_start(
    args: argparse.Namespace, settings: PipelineSettings | None, now: datetime, external_id: str
) -> RunStart:
    zone = (settings.content if settings else ContentSettings()).zone
    params: Mapping[str, Any] = {
        "fake": args.fake,
        "limit": args.limit,
        "skip_if_published": args.skip_if_published,
        "settings": settings.model_dump(mode="json") if settings else None,
    }
    return RunStart(
        external_id=external_id,
        trigger=os.environ.get("GITHUB_EVENT_NAME", "manual"),
        content_date=local_date(now, zone),
        pipeline_version=pipeline_version(),
        params=params,
    )


RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")


def _run_id(value: str) -> str:
    """`external_id` de uma execução: só os formatos que o próprio pipeline gera."""
    if not RUN_ID_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError("id de execução inválido (use letras, números, . _ -)")
    return value


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="one_percent", description="Pipeline do 1% ao Dia")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="coleta, resume e publica o conteúdo do dia")
    run.add_argument("--out", type=Path, default=Path("out"), help="pasta de saída (padrão: out)")
    run.add_argument(
        "--settings",
        type=Path,
        default=DEFAULT_SETTINGS_PATH,
        help="parâmetros da operação (padrão: config/pipeline.yaml do pacote)",
    )
    run.add_argument("--fake", action="store_true", help="resumos falsos, sem chamar o LLM")
    run.add_argument(
        "--limit",
        type=int,
        help="máximo de itens enviados ao LLM (padrão: llm.max_items_per_run da configuração)",
    )
    run.add_argument(
        "--skip-if-published",
        action="store_true",
        help="não faz nada se o latest.json já for do dia de hoje (para agendamentos repetidos)",
    )
    run.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    reprocess = commands.add_parser(
        "reprocess",
        help="refaz os cards de um dia a partir dos itens guardados (nova versão, sem publicar)",
    )
    reprocess.add_argument(
        "run", type=_run_id, help="`external_id` da execução (veja `history ops`)"
    )
    reprocess.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS_PATH)
    reprocess.add_argument("--limit", type=int, help="máximo de itens enviados ao LLM")
    reprocess.set_defaults(fake=False, now=None)
    republish = commands.add_parser(
        "republish",
        help="publica uma versão guardada do dia atual, sem chamar o LLM nem as fontes",
    )
    republish.add_argument(
        "run", type=_run_id, help="`external_id` da execução com a versão (veja `history versions`)"
    )
    republish.add_argument(
        "--out", type=Path, default=Path("out"), help="pasta do site (padrão: out)"
    )
    republish.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS_PATH)
    republish.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    add_history_parser(commands)
    return parser.parse_args(argv)


def _already_published(out_dir: Path, today: str) -> bool:
    try:
        latest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(latest, dict) and latest.get("date") == today


HANDLED_FAILURES = (
    anthropic.APIStatusError,
    anthropic.APIConnectionError,
    SummarizerError,
    ContractViolationError,
)


def _failure_exit_code(error: Exception) -> int:
    """Registra a falha esperada de uma execução e diz se vale tentar de novo."""
    if isinstance(error, anthropic.APIStatusError):
        if error.status_code in PERMANENT_STATUS_CODES:
            logger.error(
                "erro permanente da API da Anthropic (HTTP %d): %s. Verifique a chave, os "
                "créditos e as permissões; repetir não resolve.",
                error.status_code,
                error.message,
            )
            return EXIT_PERMANENT_ERROR
        logger.error("erro temporário da API da Anthropic (HTTP %d): %s",
                     error.status_code, error.message)  # fmt: skip
        return EXIT_NOT_PUBLISHED
    if isinstance(error, anthropic.APIConnectionError):
        logger.error("sem conexão com a API da Anthropic: %s", error)
        return EXIT_NOT_PUBLISHED
    if isinstance(error, SummarizerError):
        logger.error("resumos não gerados: %s", error)
        return EXIT_NOT_PUBLISHED
    logger.error("dia não publicado, conteúdo fora do contrato: %s", error)
    return EXIT_PERMANENT_ERROR


def run_reprocess(args: argparse.Namespace) -> int:
    """`reprocess RUN`: nova versão do dia a partir dos itens guardados; nada é publicado."""
    url = os.environ.get("HISTORY_DATABASE_URL")
    if not url:
        logger.error("HISTORY_DATABASE_URL não está definida.")
        return EXIT_PERMANENT_ERROR
    try:
        settings = load_settings(args.settings)
    except SettingsError as error:
        logger.error("%s.", error)
        return EXIT_PERMANENT_ERROR
    store = PostgresHistoryStore(url)
    try:
        stored = load_stored_items(store, args.run)
    except StoredRunError as error:
        logger.error("%s", error)
        return EXIT_NOT_PUBLISHED
    run = RunStart(
        external_id=f"reprocess-{uuid.uuid4().hex[:12]}",
        trigger="reprocess",
        content_date=stored.content_date,
        pipeline_version=pipeline_version(),
        params={
            "limit": args.limit,
            "settings": settings.model_dump(mode="json"),
        },
        origin_external_id=args.run,
    )
    try:
        report = reprocess_stored(
            load_config(), settings, stored, make_summarizer(args, settings), store, run
        )
    except HANDLED_FAILURES as error:
        return _failure_exit_code(error)
    logger.info("nova versão %s do dia %s: %s", run.external_id, stored.content_date, report)
    print(f"{run.external_id}: {report.cards} cards, custo US$ {report.estimated_cost_usd:.4f}")
    return EXIT_PUBLISHED


def run_republish(args: argparse.Namespace) -> int:
    """`republish RUN`: só o dia atual, com validação do contrato e a regra do mínimo."""
    url = os.environ.get("HISTORY_DATABASE_URL")
    if not url:
        logger.error("HISTORY_DATABASE_URL não está definida.")
        return EXIT_PERMANENT_ERROR
    try:
        settings = load_settings(args.settings)
    except SettingsError as error:
        logger.error("%s.", error)
        return EXIT_PERMANENT_ERROR
    now: datetime = args.now or datetime.now(UTC)
    try:
        content = load_stored_day(PostgresHistoryStore(url), args.run)
        published = republish_day(
            content, args.out, local_date(now, settings.content.zone), settings.content
        )
    except StoredRunError as error:
        logger.error("%s", error)
        return EXIT_NOT_PUBLISHED
    except (PastDayError, ContractViolationError) as error:
        logger.error("versão não republicada: %s", error)
        return EXIT_PERMANENT_ERROR
    if not published:
        logger.error("versão não republicada: abaixo do mínimo de cards; o site não mudou")
        return EXIT_NOT_PUBLISHED
    logger.info("versão %s republicada", args.run)
    return EXIT_PUBLISHED


def main(argv: Sequence[str] | None = None) -> int:
    """Códigos de saída: `EXIT_PUBLISHED`, `EXIT_NOT_PUBLISHED` ou `EXIT_PERMANENT_ERROR`."""
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    if args.command == "history":
        return run_history(args)
    if args.command == "reprocess":
        return run_reprocess(args)
    if args.command == "republish":
        return run_republish(args)

    history = make_history_store(args)
    external_id = new_external_id()
    now: datetime = args.now or datetime.now(UTC)
    try:
        settings = load_settings(args.settings)
    except SettingsError as error:
        logger.error("%s. Nada foi coletado; o conteúdo anterior continua valendo.", error)
        history.finish_run(
            _run_start(args, None, now, external_id),
            RunOutcome(status="failed", reason="invalid_settings", cost_usd=0.0),
        )
        return EXIT_PERMANENT_ERROR

    run = _run_start(args, settings, now, external_id)
    today = run.content_date.isoformat()
    if args.skip_if_published and _already_published(args.out, today):
        logger.info("dia %s já publicado; nada a fazer", today)
        history.finish_run(
            run, RunOutcome(status="skipped", reason="already_published", cost_usd=0.0)
        )
        return EXIT_PUBLISHED

    pipeline_started = False
    try:
        config = load_config()
        with make_http_client() as client:
            sources = build_sources(
                config,
                client,
                paper_window=settings.content.windows.max_age["paper"],
                arxiv_interval=make_arxiv_interval(),
            )
            summarizer = make_summarizer(args, settings)
            pipeline_started = True  # daqui em diante o próprio pipeline grava a falha
            report = run_pipeline(
                config, settings, sources, summarizer, now, args.out, history=history, run=run
            )
    except HANDLED_FAILURES as error:
        return _failure_exit_code(error)
    except Exception as error:
        if not pipeline_started:  # falha de preparação (chave, fontes, configuração): H1-2
            history.finish_run(
                run,
                RunOutcome(status="failed", reason=describe_failure(error), cost_usd=0.0),
            )
        raise
    return EXIT_PUBLISHED if report.published else EXIT_NOT_PUBLISHED
