"""`history provision`: cria as credenciais do banco e as cadastra no GitHub (T322).

Roda na máquina do autor, com o endereço do dono do banco (`HISTORY_ADMIN_URL`). Cria as funções,
gera uma senha aleatória para cada uma e cadastra os endereços como secrets, sempre pela entrada
padrão do `gh`. Nenhuma senha é impressa, gravada em arquivo ou passada como argumento. Rodar de
novo troca as senhas.

Os endereços usam o host direto do Neon: o `-pooler` recusa os limites de tempo que o código
configura na conexão.
"""

import argparse
import json
import secrets
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from psycopg import sql
from sqlalchemy.engine import URL, make_url

from one_percent.history.database import create_history_engine
from one_percent.history.roles import OWNER, READER, WRITER, bootstrap_roles

ADMIN_VARIABLE = "HISTORY_ADMIN_URL"
WRITER_SECRET = "HISTORY_DATABASE_URL"  # noqa: S105 - nome do secret, não a senha
OWNER_SECRET = "HISTORY_MIGRATION_URL"  # noqa: S105 - nome do secret, não a senha
READER_SECRET = "HISTORY_BACKUP_URL"  # noqa: S105 - nome do secret, não a senha
ENVIRONMENT = "production"
PASSWORD_BYTES = 32
POOLER_SUFFIX = "-pooler"
EXIT_OK = 0
EXIT_FAILED = 1


class ProvisionError(RuntimeError):
    """Falha com uma mensagem que diz ao autor o que fazer. Nunca traz endereços nem senhas."""


@dataclass(frozen=True)
class GhResult:
    returncode: int
    stdout: str
    stderr: str


class Gh(Protocol):
    def run(self, args: Sequence[str], stdin: str | None = None) -> GhResult: ...


class SubprocessGh:
    """O `gh` de verdade. O valor dos secrets vai pela entrada padrão, nunca nos argumentos."""

    def __init__(self, command: Sequence[str] = ("gh",)) -> None:
        self._command = list(command)

    def run(self, args: Sequence[str], stdin: str | None = None) -> GhResult:
        try:
            done = subprocess.run(  # noqa: S603 - comando e argumentos fixos no código
                [*self._command, *args],
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return GhResult(127, "", type(error).__name__)
        return GhResult(done.returncode, done.stdout, done.stderr)


def make_gh() -> Gh:
    return SubprocessGh()


def read_admin_url(
    environ: Mapping[str, str], env_file: Path | None = None, variable: str = ADMIN_VARIABLE
) -> str:
    """O endereço do dono do banco: da variável de ambiente ou de uma linha do `--env-file`."""
    if env_file is None:
        value = environ.get(variable)
        where = f"a variável de ambiente {variable}"
    else:
        value = _read_env_file(env_file).get(variable)
        where = f"a variável {variable} do arquivo {env_file}"
    if not value:
        raise ProvisionError(
            f"Defina {where} com o endereço do dono do banco (copie da tela de conexão do Neon)."
        )
    return value


def _read_env_file(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values: dict[str, str] = {}
    for raw in lines:
        line = raw.strip().removeprefix("export ").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip("\"'")
    return values


def direct_host_url(admin_url: str, role: str, password: str) -> str:
    """Endereço de `role` no mesmo banco, com o host direto e sem parâmetros extras."""
    return _role_url(_parse(admin_url), role, password)


def _parse(admin_url: str) -> URL:
    try:
        parsed = make_url(admin_url)
    except Exception:
        raise ProvisionError("O endereço do banco não é um endereço Postgres válido.") from None
    if not parsed.host or not parsed.database:
        raise ProvisionError("O endereço do banco precisa ter host e nome do banco.")
    first, dot, rest = parsed.host.partition(".")
    host = first.removesuffix(POOLER_SUFFIX) + dot + rest
    return parsed.set(drivername="postgresql", host=host, query={})


def _role_url(admin: URL, role: str, password: str) -> str:
    return admin.set(username=role, password=password).render_as_string(hide_password=False)


def _confirm_with_input(prompt: str) -> bool:
    try:
        answer = input(f"{prompt}\nContinuar? [s/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in {"s", "sim", "y", "yes"}


def provision(
    admin_url: str,
    repo: str,
    gh: Gh,
    *,
    confirm: Callable[[str], bool] = _confirm_with_input,
    out: Callable[[str], None] = print,
) -> None:
    admin = _parse(admin_url)
    prompt = (
        f"Vou configurar o histórico:\n  host: {admin.host}\n  banco: {admin.database}\n"
        f"  repositório: {repo}\n"
        "As senhas das funções do banco serão trocadas e os secrets, substituídos."
    )
    if not confirm(prompt):
        raise ProvisionError("Operação cancelada. Nada foi alterado.")

    # O GitHub primeiro: se falhar aqui, o banco continua intacto.
    _ensure_environment(gh, repo, _current_user_id(gh))

    passwords = {role: secrets.token_urlsafe(PASSWORD_BYTES) for role in (OWNER, WRITER, READER)}
    _apply_roles(admin, passwords)
    out("Funções do banco criadas e com senhas novas.")

    repeat = (
        " As senhas do banco já foram trocadas; repita o mesmo comando para trocar de novo e "
        "cadastrar os secrets."
    )
    _set_secret(gh, repo, WRITER_SECRET, _role_url(admin, WRITER, passwords[WRITER]), None, repeat)
    out(f"Secret {WRITER_SECRET} cadastrado no repositório.")
    _set_secret(
        gh, repo, OWNER_SECRET, _role_url(admin, OWNER, passwords[OWNER]), ENVIRONMENT, repeat
    )
    out(f"Secret {OWNER_SECRET} cadastrado no ambiente {ENVIRONMENT}.")
    _set_secret(gh, repo, READER_SECRET, _role_url(admin, READER, passwords[READER]), None, repeat)
    out(f"Secret {READER_SECRET} cadastrado no repositório (backup).")


def _first_line(result: GhResult) -> str:
    lines = (result.stderr or result.stdout).strip().splitlines()
    return lines[0][:200] if lines else f"código {result.returncode}"


def _current_user_id(gh: Gh) -> int:
    result = gh.run(["api", "user"])
    try:
        if result.returncode == 0:
            return int(json.loads(result.stdout)["id"])
    except (ValueError, KeyError, TypeError):
        pass
    raise ProvisionError(
        f"Não consegui consultar sua conta no GitHub ({_first_line(result)}). "
        "Nada foi alterado no banco. Confira o login do gh e repita o comando."
    )


def _ensure_environment(gh: Gh, repo: str, user_id: int) -> None:
    path = f"repos/{repo}/environments/{ENVIRONMENT}"
    found = gh.run(["api", path])
    if found.returncode == 0:
        # Já existe: as regras ficam como estão, mas o secret do dono só entra se elas protegem.
        _require_protection(gh, path, found)
        return
    if "404" not in found.stderr:
        raise _environment_error(found)
    body = {
        "reviewers": [{"type": "User", "id": user_id}],
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
    }
    created = gh.run(["api", "-X", "PUT", path, "--input", "-"], json.dumps(body))
    if created.returncode != 0:
        raise _environment_error(created)
    policy = gh.run(
        ["api", "-X", "POST", f"{path}/deployment-branch-policies", "--input", "-"],
        json.dumps({"name": "main", "type": "branch"}),
    )
    if policy.returncode != 0:
        raise _environment_error(policy)


def _require_protection(gh: Gh, path: str, environment: GhResult) -> None:
    """Falha se o ambiente não exige revisor ou não limita o deploy ao branch `main`.

    O `if: github.ref == 'refs/heads/main'` dos workflows se remove num branch; só a política do
    ambiente segura o secret do dono (DROP/DELETE) contra quem tem escrita no repositório.
    """
    problems: list[str] = []
    try:
        data = json.loads(environment.stdout)
        rules = data.get("protection_rules") or []
        has_reviewer = any(
            rule.get("type") == "required_reviewers" and rule.get("reviewers") for rule in rules
        )
        custom = (data.get("deployment_branch_policy") or {}).get("custom_branch_policies")
    except (ValueError, AttributeError):
        raise _unverifiable_environment(_first_line(environment)) from None
    if not has_reviewer:
        problems.append("não exige revisor (Required reviewers)")
    if custom is True:
        policies = gh.run(["api", f"{path}/deployment-branch-policies"])
        try:
            names = {p["name"] for p in json.loads(policies.stdout)["branch_policies"]}
        except (ValueError, KeyError, TypeError):
            raise _unverifiable_environment(_first_line(policies)) from None
        if policies.returncode != 0 or names != {"main"}:
            problems.append("não limita o deploy só ao branch main")
    else:
        problems.append("não limita o deploy só ao branch main")
    if problems:
        raise ProvisionError(
            f"O ambiente {ENVIRONMENT} já existe, mas {' e '.join(problems)}. Sem isso, qualquer "
            "branch com escrita no repositório leria o secret do dono do banco. Nada foi alterado "
            f"no banco. Em Settings > Environments > {ENVIRONMENT}, exija você como revisor e "
            "restrinja os branches a main (ou apague o ambiente para o comando recriá-lo) e "
            "repita o comando."
        )


def _unverifiable_environment(detail: str) -> ProvisionError:
    return ProvisionError(
        f"Não consegui verificar as regras do ambiente {ENVIRONMENT} ({detail}). Nada foi "
        "alterado no banco. Corrija e repita o comando."
    )


def _environment_error(result: GhResult) -> ProvisionError:
    return ProvisionError(
        f"Não consegui criar o ambiente {ENVIRONMENT} no GitHub ({_first_line(result)}). "
        "Nada foi alterado no banco. Corrija e repita o comando."
    )


def _apply_roles(admin: URL, passwords: Mapping[str, str]) -> None:
    engine = create_history_engine(
        admin.render_as_string(hide_password=False), connect_timeout=10, statement_timeout=60
    )
    try:
        # Uma transação só: ou todas as funções ficam com a senha nova, ou nenhuma.
        with engine.begin() as connection:
            bootstrap_roles(connection)
            for role, password in passwords.items():
                statement = sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
                connection.exec_driver_sql(statement.as_string(None))
    except Exception as error:
        # Só o tipo: a mensagem do SQLAlchemy repete o comando, e ele contém a senha.
        raise ProvisionError(
            f"Não consegui configurar o banco ({type(error).__name__}). Nada foi cadastrado no "
            "GitHub. Confira o endereço e a senha do dono do banco e repita o comando."
        ) from None
    finally:
        engine.dispose()


def _set_secret(
    gh: Gh, repo: str, name: str, value: str, environment: str | None, repeat: str
) -> None:
    args = ["secret", "set", name, "--repo", repo]
    if environment:
        args += ["--env", environment]
    result = gh.run(args, value)
    if result.returncode != 0:
        raise ProvisionError(
            f"Não consegui cadastrar o secret {name} ({_first_line(result)}).{repeat}"
        )


def add_provision_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "provision",
        help="cria as funções do banco e cadastra os secrets no GitHub (troca as senhas)",
    )
    parser.add_argument("--env-file", type=Path, help="arquivo com o endereço do dono do banco")
    parser.add_argument(
        "--env-var",
        default=ADMIN_VARIABLE,
        help=f"nome da variável com o endereço (padrão: {ADMIN_VARIABLE})",
    )
    parser.add_argument("--repo", help="DONO/REPOSITÓRIO (padrão: o do diretório atual, via gh)")
    parser.add_argument("--yes", action="store_true", help="não pede confirmação")


def run_provision(args: argparse.Namespace, environ: Mapping[str, str]) -> int:
    gh = make_gh()
    try:
        admin_url = read_admin_url(environ, args.env_file, args.env_var)
        repo = args.repo or _current_repo(gh)
        provision(
            admin_url,
            repo,
            gh,
            confirm=(lambda prompt: True) if args.yes else _confirm_with_input,
        )
    except ProvisionError as error:
        print(str(error), file=sys.stderr)
        return EXIT_FAILED
    print("Pronto. Próximo passo: rodar o workflow db-migrate (docs/ops/historico.md).")
    return EXIT_OK


def _current_repo(gh: Gh) -> str:
    result = gh.run(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"])
    repo = result.stdout.strip()
    if result.returncode != 0 or "/" not in repo:
        raise ProvisionError(
            "Não consegui descobrir o repositório. Rode da pasta do projeto ou passe "
            "--repo DONO/REPOSITÓRIO."
        )
    return repo
