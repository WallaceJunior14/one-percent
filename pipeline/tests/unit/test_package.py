from importlib.metadata import PackageNotFoundError

import pytest

import one_percent
from one_percent import cli


def test_package_exposes_version() -> None:
    assert one_percent.__version__ == "0.1.0"


def test_pipeline_version_does_not_depend_on_the_installed_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def not_installed(name: str) -> str:
        raise PackageNotFoundError(name)

    # No workflow o pacote não é instalado (só PYTHONPATH=src); a versão vem do próprio código.
    monkeypatch.setattr(cli, "version", not_installed, raising=False)
    monkeypatch.setenv("GITHUB_SHA", "0123456789abcdef0123")

    assert cli.pipeline_version() == "0.1.0+0123456789ab"


@pytest.mark.parametrize("command", ["reprocess", "republish"])
@pytest.mark.parametrize(
    "value", ["a b", "a;rm -rf /", "x" * 81, "../etc", "$(id)", "a\nb", "é", "-x"]
)
def test_run_id_argument_rejects_unexpected_formats(
    command: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        cli._parse_args([command, value])

    assert stop.value.code == 2


@pytest.mark.parametrize(
    "value", ["gh-123-1-0a1b2c3d4e5f", "local-0a1b2c3d4e5f", "import-2026-11-01-0123456789abcdef"]
)
def test_run_id_argument_accepts_the_ids_the_pipeline_generates(value: str) -> None:
    assert cli._parse_args(["republish", value]).run == value
