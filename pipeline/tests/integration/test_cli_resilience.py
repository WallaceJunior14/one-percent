"""O histórico não impede a publicação nem esconde falhas de preparação (CR-001, CR-012)."""

from pathlib import Path

import httpx
import pytest

from one_percent import cli
from one_percent.history.store import InMemoryHistoryStore
from one_percent.summarizer.fake import FakeSummarizer
from tests.helpers import fixture_bytes

NOW = "2026-11-01T10:00:00+00:00"


def _mocked_network(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=fixture_bytes("rss_basic.xml"))


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(_mocked_network)
    monkeypatch.setattr(cli, "make_http_client", lambda: httpx.Client(transport=transport))
    monkeypatch.setattr(cli, "make_arxiv_interval", lambda: 0.0)


@pytest.mark.parametrize(
    "url", ["isto não é um endereço", "mysql://u:p@host.invalid/db", "postgresql+nodriver://u@h/d"]
)
@pytest.mark.usefixtures("network")
def test_malformed_history_url_does_not_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", url)
    monkeypatch.setattr(cli.anthropic, "Anthropic", lambda: object())
    built: list[object] = []

    def fake_summarizer(client: object, settings: object, **kwargs: object) -> FakeSummarizer:
        built.append(kwargs["month_projection"])
        return FakeSummarizer()

    monkeypatch.setattr(cli, "AnthropicSummarizer", fake_summarizer)

    exit_code = cli.main(["run", "--out", str(tmp_path), "--now", NOW])

    assert exit_code == cli.EXIT_NOT_PUBLISHED  # só 1 fonte falsa: abaixo do mínimo, sem traceback
    assert len(built) == 1


def test_month_projection_with_malformed_url_fails_only_when_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HISTORY_DATABASE_URL", "isto não é um endereço")
    args = cli._parse_args(["run", "--now", NOW])

    projection = cli.make_month_projection(args, cli.load_settings(args.settings))

    assert projection is not None
    with pytest.raises(Exception):  # noqa: B017, PT011 - o alerta de orçamento captura qualquer erro
        projection(0.1)


@pytest.mark.usefixtures("network")
def test_failure_before_the_pipeline_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InMemoryHistoryStore()
    monkeypatch.setattr(cli, "make_history_store", lambda args: store)

    def no_key(args: object, settings: object) -> None:
        raise RuntimeError("chave ausente")

    monkeypatch.setattr(cli, "make_summarizer", no_key)

    with pytest.raises(RuntimeError):
        cli.main(["run", "--out", str(tmp_path), "--now", NOW])

    [run] = store.list_runs()
    assert run.status == "failed"
    assert run.reason is not None and "chave ausente" in run.reason
