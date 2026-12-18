import json
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from one_percent.history import provision as provision_module
from one_percent.history.database import create_history_engine
from one_percent.history.provision import (
    GhResult,
    ProvisionError,
    SubprocessGh,
    direct_host_url,
    provision,
    read_admin_url,
)
from tests.integration.history.conftest import TestDatabase

REPO = "autor/one-percent"
ROLES = ("history_owner", "history_writer", "history_reader")


@dataclass
class FakeGh:
    """`gh` falso: registra cada chamada (argumentos e entrada padrão) e responde por roteiro."""

    environment_exists: bool = False
    reviewers: bool = True
    """O ambiente existente exige revisor."""
    branch_policies: tuple[str, ...] = ("main",)
    """Branches liberados pelo ambiente existente; vazio = qualquer branch."""
    failing: tuple[str, ...] = ()
    """Prefixo dos argumentos (juntos por espaço) que devem falhar."""
    calls: list[tuple[tuple[str, ...], str | None]] = field(default_factory=list)

    def run(self, args: Sequence[str], stdin: str | None = None) -> GhResult:
        self.calls.append((tuple(args), stdin))
        line = " ".join(args)
        if any(line.startswith(prefix) for prefix in self.failing):
            return GhResult(1, "", "boom (HTTP 500)")
        if args[:2] == ["repo", "view"]:
            return GhResult(0, REPO + "\n", "")
        if args == ["api", "user"]:
            return GhResult(0, json.dumps({"id": 42, "login": "autor"}), "")
        if args == ["api", f"repos/{REPO}/environments/production"]:
            if not self.environment_exists:
                return GhResult(1, "", "404")
            return GhResult(0, json.dumps(self._environment()), "")
        if args == ["api", f"repos/{REPO}/environments/production/deployment-branch-policies"]:
            policies = [{"name": name, "type": "branch"} for name in self.branch_policies]
            return GhResult(
                0, json.dumps({"total_count": len(policies), "branch_policies": policies}), ""
            )
        return GhResult(0, "", "")

    def _environment(self) -> dict[str, object]:
        rules: list[dict[str, object]] = []
        if self.reviewers:
            rules.append({"type": "required_reviewers", "reviewers": [{"type": "User"}]})
        policy = (
            {"protected_branches": False, "custom_branch_policies": True}
            if self.branch_policies
            else None
        )
        return {"name": "production", "protection_rules": rules, "deployment_branch_policy": policy}

    def secrets(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for args, stdin in self.calls:
            if args[:2] == ("secret", "set"):
                assert stdin is not None
                found[args[2]] = stdin
        return found

    def commands(self, prefix: str) -> list[tuple[tuple[str, ...], str | None]]:
        return [call for call in self.calls if " ".join(call[0]).startswith(prefix)]


@pytest.fixture(autouse=True)
def restore_roles(server_url: str) -> Iterator[None]:
    """As funções são do servidor inteiro: nenhuma senha pode sobrar para os outros testes."""
    yield
    engine = create_history_engine(server_url)
    with engine.begin() as connection:
        for role in ROLES:
            connection.execute(text(f"alter role {role} password null"))
    engine.dispose()


def _yes(prompt: str) -> bool:
    return True


def _run(
    database: TestDatabase,
    gh: FakeGh,
    out: list[str] | None = None,
    confirm: Callable[[str], bool] = _yes,
) -> None:
    lines = out if out is not None else []
    provision(database.admin_url, REPO, gh, confirm=confirm, out=lines.append)


def _identity(url: str) -> str:
    engine = create_history_engine(url)
    with engine.connect() as connection:
        value = connection.scalar(text("select current_user"))
        connection.rollback()
    engine.dispose()
    return str(value)


def _password(url: str) -> str:
    password = make_url(url).password
    assert password
    return password


def test_creates_working_credentials_and_registers_them_as_secrets(
    test_database: TestDatabase,
) -> None:
    gh = FakeGh()

    _run(test_database, gh)

    secrets = gh.secrets()
    assert set(secrets) == {
        "HISTORY_DATABASE_URL",
        "HISTORY_MIGRATION_URL",
        "HISTORY_BACKUP_URL",
    }
    assert _identity(secrets["HISTORY_BACKUP_URL"]) == "history_reader"
    assert _identity(secrets["HISTORY_DATABASE_URL"]) == "history_writer"
    assert _identity(secrets["HISTORY_MIGRATION_URL"]) == "history_owner"
    # Repositório para o writer; ambiente `production` para o owner.
    [writer_call] = gh.commands("secret set HISTORY_DATABASE_URL")
    [owner_call] = gh.commands("secret set HISTORY_MIGRATION_URL")
    assert "--env" not in writer_call[0]
    assert owner_call[0][owner_call[0].index("--env") + 1] == "production"
    assert all(args[args.index("--repo") + 1] == REPO for args, _ in (writer_call, owner_call))


def test_passwords_never_appear_in_arguments_or_output(
    test_database: TestDatabase, capsys: pytest.CaptureFixture[str]
) -> None:
    gh = FakeGh()
    lines: list[str] = []

    _run(test_database, gh, lines)

    passwords = [_password(url) for url in gh.secrets().values()]
    shown = capsys.readouterr()
    everything = "\n".join([shown.out, shown.err, *lines, *(" ".join(a) for a, _ in gh.calls)])
    assert len(passwords) == 3
    for password in passwords:
        assert len(password) >= 32
        assert password not in everything
    assert all(stdin is not None for args, stdin in gh.calls if args[:2] == ("secret", "set"))


def test_running_again_replaces_the_passwords(test_database: TestDatabase) -> None:
    first, second = FakeGh(), FakeGh()
    _run(test_database, first)
    _run(test_database, second)

    old = first.secrets()["HISTORY_DATABASE_URL"]
    assert _password(old) != _password(second.secrets()["HISTORY_DATABASE_URL"])
    with pytest.raises(OperationalError):
        _identity(old)
    assert _identity(second.secrets()["HISTORY_DATABASE_URL"]) == "history_writer"


def test_declining_the_confirmation_changes_nothing(
    test_database: TestDatabase, server_url: str
) -> None:
    gh = FakeGh()
    prompts: list[str] = []

    def decline(prompt: str) -> bool:
        prompts.append(prompt)
        return False

    with pytest.raises(ProvisionError, match="cancel"):
        _run(test_database, gh, confirm=decline)

    [prompt] = prompts
    assert "127.0.0.1" in prompt
    assert test_database.name in prompt
    assert REPO in prompt
    assert _password(test_database.admin_url) not in prompt
    assert gh.commands("secret") == []
    assert gh.commands("api -X") == []
    engine = create_history_engine(server_url)
    with engine.connect() as connection:
        protected = connection.scalar(
            text(
                "select count(*) from pg_authid "
                "where rolname = 'history_writer' and rolpassword is not null"
            )
        )
    engine.dispose()
    assert protected == 0


def test_creates_the_production_environment_with_the_author_as_reviewer_and_only_main(
    test_database: TestDatabase,
) -> None:
    gh = FakeGh(environment_exists=False)

    _run(test_database, gh)

    [(put_args, put_body)] = gh.commands("api -X PUT")
    assert put_args[3] == f"repos/{REPO}/environments/production"
    body = json.loads(put_body or "")
    assert body["reviewers"] == [{"type": "User", "id": 42}]
    assert body["deployment_branch_policy"] == {
        "protected_branches": False,
        "custom_branch_policies": True,
    }
    [(post_args, post_body)] = gh.commands("api -X POST")
    assert post_args[3] == f"repos/{REPO}/environments/production/deployment-branch-policies"
    assert json.loads(post_body or "") == {"name": "main", "type": "branch"}


def test_keeps_an_existing_production_environment(test_database: TestDatabase) -> None:
    gh = FakeGh(environment_exists=True)

    _run(test_database, gh)

    assert gh.commands("api -X") == []
    assert set(gh.secrets()) == {
        "HISTORY_DATABASE_URL",
        "HISTORY_MIGRATION_URL",
        "HISTORY_BACKUP_URL",
    }


@pytest.mark.parametrize(
    ("gh", "missing"),
    [
        (FakeGh(environment_exists=True, reviewers=False), "revisor"),
        (FakeGh(environment_exists=True, branch_policies=()), "main"),
        (FakeGh(environment_exists=True, branch_policies=("main", "dev")), "main"),
    ],
)
def test_refuses_an_unprotected_existing_environment_before_touching_anything(
    test_database: TestDatabase, gh: FakeGh, missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object) -> None:
        raise AssertionError("o banco não pode ser alterado")

    monkeypatch.setattr(provision_module, "_apply_roles", forbidden)

    with pytest.raises(ProvisionError, match=missing) as error:
        _run(test_database, gh)

    assert "nada foi alterado" in str(error.value).lower()
    assert gh.commands("secret") == []  # o secret do dono nunca vai para um ambiente aberto


def test_github_failure_before_the_database_leaves_the_database_untouched(
    test_database: TestDatabase,
) -> None:
    gh = FakeGh(failing=("api -X PUT",))

    with pytest.raises(ProvisionError, match="ambiente") as error:
        _run(test_database, gh)

    assert "nada foi alterado no banco" in str(error.value).lower()
    assert gh.commands("secret") == []


def test_secret_failure_says_what_to_repeat(test_database: TestDatabase) -> None:
    gh = FakeGh(failing=("secret set HISTORY_MIGRATION_URL",))

    with pytest.raises(ProvisionError) as error:
        _run(test_database, gh)

    message = str(error.value)
    assert "HISTORY_MIGRATION_URL" in message
    assert "repita" in message.lower()
    assert "senhas" in message.lower()
    assert _password(gh.secrets()["HISTORY_DATABASE_URL"]) not in message


def test_database_failure_registers_nothing_and_hides_the_address(
    test_database: TestDatabase,
) -> None:
    gh = FakeGh()
    broken = make_url(test_database.admin_url).set(password="senha-errada-xyz")  # noqa: S106

    with pytest.raises(ProvisionError) as error:
        provision(
            broken.render_as_string(hide_password=False), REPO, gh, confirm=_yes, out=lambda _: None
        )

    assert "senha-errada-xyz" not in str(error.value)
    assert gh.commands("secret") == []


def test_builds_addresses_with_the_direct_host() -> None:
    pooled = (
        "postgresql://owner:pw@ep-cool-123-pooler.sa-east-1.aws.neon.tech/neondb?sslmode=require"
    )

    url = direct_host_url(pooled, "history_writer", "novo-segredo")

    parsed = make_url(url)
    assert parsed.host == "ep-cool-123.sa-east-1.aws.neon.tech"
    assert (parsed.username, parsed.password, parsed.database) == (
        "history_writer",
        "novo-segredo",
        "neondb",
    )
    assert url.startswith("postgresql://")
    assert "pooler" not in url
    assert not parsed.query


def test_reads_the_admin_address_from_the_environment_or_a_file(tmp_path: Path) -> None:
    env_file = tmp_path / "neon.env"
    env_file.write_text(
        '# comentário\nOUTRA=1\nexport NEON_ADMIN="postgresql://a:b@h/db"\n', encoding="utf-8"
    )

    assert read_admin_url({"HISTORY_ADMIN_URL": "postgresql://x:y@h/db"}) == "postgresql://x:y@h/db"
    assert read_admin_url({}, env_file=env_file, variable="NEON_ADMIN") == "postgresql://a:b@h/db"
    with pytest.raises(ProvisionError, match="HISTORY_ADMIN_URL"):
        read_admin_url({})
    with pytest.raises(ProvisionError, match="NEON_ADMIN"):
        read_admin_url({}, env_file=tmp_path / "vazio.env", variable="NEON_ADMIN")


def test_subprocess_gh_sends_the_value_on_standard_input(tmp_path: Path) -> None:
    script = tmp_path / "fake_gh.py"
    record = tmp_path / "record.json"
    script.write_text(
        "import json, sys\n"
        f"open({str(record)!r}, 'w').write(json.dumps([sys.argv[1:], sys.stdin.read()]))\n"
        "print('ok')\n",
        encoding="utf-8",
    )

    result = SubprocessGh([sys.executable, str(script)]).run(["secret", "set", "X"], stdin="valor")

    assert result == GhResult(0, "ok\n", "")
    assert json.loads(record.read_text(encoding="utf-8")) == [["secret", "set", "X"], "valor"]


def test_command_line_runs_provision_with_the_confirmation_flag(
    test_database: TestDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from one_percent import cli

    gh = FakeGh()
    monkeypatch.setattr(provision_module, "make_gh", lambda: gh)
    monkeypatch.setenv("HISTORY_ADMIN_URL", test_database.admin_url)

    assert cli.main(["history", "provision", "--repo", REPO, "--yes"]) == 0

    output = capsys.readouterr()
    assert set(gh.secrets()) == {
        "HISTORY_DATABASE_URL",
        "HISTORY_MIGRATION_URL",
        "HISTORY_BACKUP_URL",
    }
    assert _password(test_database.admin_url) not in output.out + output.err
    assert "HISTORY_DATABASE_URL" in output.out


def test_command_line_reports_failures_without_a_traceback(
    test_database: TestDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from one_percent import cli

    monkeypatch.setattr(provision_module, "make_gh", lambda: FakeGh(failing=("secret set",)))
    monkeypatch.setenv("HISTORY_ADMIN_URL", test_database.admin_url)

    assert cli.main(["history", "provision", "--repo", REPO, "--yes"]) == 1

    assert "repita" in capsys.readouterr().err.lower()
