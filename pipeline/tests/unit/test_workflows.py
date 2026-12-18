"""Regras dos workflows do GitHub Actions (CR-002, SEC-001 a SEC-003)."""

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from one_percent.config.settings import load_settings
from one_percent.sources import RETRY_BUDGET_SECONDS

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
DAILY = WORKFLOWS / "daily-content.yml"
LOCK = ROOT / "pipeline" / "requirements.lock"
COLLECTION_MARGIN_MINUTES = 3 + RETRY_BUDGET_SECONDS / 60
"""Coleta das fontes, instalação e publicação (~3 min) mais o orçamento de novas tentativas."""


def _load(path: Path) -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return workflow


def _jobs_with_api_key(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [job for job in workflow["jobs"].values() if "ANTHROPIC_API_KEY" in yaml.dump(job)]


def _run_scripts(job: dict[str, Any]) -> str:
    return "\n".join(step.get("run", "") for step in job["steps"])


def test_two_attempts_fit_in_the_job_timeout() -> None:
    [job] = _jobs_with_api_key(_load(DAILY))
    pause = re.search(r"sleep (\d+)", _run_scripts(job))
    assert pause is not None

    batch_minutes = load_settings().llm.batch_timeout_minutes
    attempt_minutes = batch_minutes + COLLECTION_MARGIN_MINUTES
    assert 2 * attempt_minutes + int(pause.group(1)) / 60 < job["timeout-minutes"]


def test_job_with_api_key_cannot_write_to_the_repository() -> None:
    workflow = _load(DAILY)
    assert workflow.get("permissions", {}) == {}

    for job in _jobs_with_api_key(workflow):
        assert job["permissions"] == {"contents": "read"}
        checkouts = [s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")]
        assert all(step["with"]["persist-credentials"] is False for step in checkouts)


def test_job_with_write_access_runs_no_project_code() -> None:
    jobs = _load(DAILY)["jobs"].values()
    writers = [job for job in jobs if job["permissions"].get("contents") == "write"]

    assert len(writers) == 1
    assert not re.search(r"\b(pip|python|npm|node)\b", _run_scripts(writers[0]))


def test_daily_run_installs_locked_dependencies_with_hashes() -> None:
    [job] = _jobs_with_api_key(_load(DAILY))
    scripts = _run_scripts(job)

    assert "pip install --require-hashes -r pipeline/requirements.lock" in scripts
    assert "pip install -e" not in scripts


def test_lock_covers_every_runtime_dependency() -> None:
    pyproject = tomllib.loads((ROOT / "pipeline" / "pyproject.toml").read_text(encoding="utf-8"))
    locked = set(re.findall(r"^([a-z0-9-]+)==", LOCK.read_text(encoding="utf-8"), re.MULTILINE))

    for requirement in pyproject["project"]["dependencies"]:
        name = re.split(r"[<>=!~\[; ]", requirement, maxsplit=1)[0].lower().replace("_", "-")
        assert name in locked, f"{name} não está em requirements.lock"


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_actions_are_pinned_by_commit_sha(path: Path) -> None:
    uses = re.findall(r"uses:\s*(\S+)", path.read_text(encoding="utf-8"))

    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action), action


MIGRATE = WORKFLOWS / "db-migrate.yml"


def _triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    # O YAML 1.1 lê a chave `on` como o booleano True.
    triggers = workflow.get("on", workflow.get(True))
    return triggers if isinstance(triggers, dict) else {name: None for name in triggers}


def _steps_mentioning(workflow: dict[str, Any], secret: str) -> list[dict[str, Any]]:
    return [
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if secret in yaml.dump(step)
    ]


def test_migrations_require_production_environment() -> None:
    workflow = _load(MIGRATE)

    assert list(_triggers(workflow)) == ["workflow_dispatch"]
    assert workflow.get("permissions", {}) == {}
    [job] = workflow["jobs"].values()
    assert job["environment"] == "production"
    assert job["permissions"] == {"contents": "read"}
    assert "refs/heads/main" in job["if"]
    checkouts = [s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")]
    assert all(step["with"]["persist-credentials"] is False for step in checkouts)


def test_migrations_install_locked_dependencies_with_hashes() -> None:
    [job] = _load(MIGRATE)["jobs"].values()

    assert "pip install --require-hashes -r pipeline/requirements.lock" in _run_scripts(job)


def test_migration_secret_is_scoped_to_the_migration_step() -> None:
    workflow = _load(MIGRATE)

    [step] = _steps_mentioning(workflow, "HISTORY_MIGRATION_URL")
    assert "alembic upgrade head" in step["run"]
    assert step["env"]["HISTORY_DATABASE_URL"] == "${{ secrets.HISTORY_MIGRATION_URL }}"
    assert "env" not in workflow
    assert all("env" not in job for job in workflow["jobs"].values())


def test_database_secret_is_scoped_to_steps() -> None:
    workflow = _load(DAILY)

    assert "HISTORY_DATABASE_URL" not in yaml.dump(
        {k: v for k, v in workflow.items() if k != "jobs"}
    )
    for job in workflow["jobs"].values():
        assert "HISTORY_DATABASE_URL" not in yaml.dump(job.get("env", {}))
    steps = _steps_mentioning(workflow, "HISTORY_DATABASE_URL")
    assert [step["name"] for step in steps] == [
        "Generate content (up to 2 attempts)",
        "Republish stored version",
        "Confirm",
    ]
    for step in steps:
        assert step["env"]["HISTORY_DATABASE_URL"] == "${{ secrets.HISTORY_DATABASE_URL }}"


def test_confirm_job_runs_after_publish_and_cannot_write_to_the_repository() -> None:
    confirm = _load(DAILY)["jobs"]["confirm"]

    assert confirm["needs"] == "publish"
    assert confirm["permissions"] == {"contents": "read"}
    assert "ANTHROPIC_API_KEY" not in yaml.dump(confirm)
    checkouts = [s for s in confirm["steps"] if s.get("uses", "").startswith("actions/checkout@")]
    assert all(step["with"]["persist-credentials"] is False for step in checkouts)
    assert "pip install --require-hashes -r pipeline/requirements.lock" in _run_scripts(confirm)


def test_confirm_never_fails_the_daily_run() -> None:
    workflow = _load(DAILY)
    confirm = workflow["jobs"]["confirm"]
    [step] = [s for s in confirm["steps"] if s.get("name") == "Confirm"]

    assert confirm["continue-on-error"] is True
    assert all("confirm" not in _needs(job) for job in workflow["jobs"].values())
    # Cada comando termina em `|| echo`, e `import-site` roda mesmo se `confirm` falhar.
    commands = [line for line in step["run"].splitlines() if "one_percent history" in line]
    assert [c.split("history ")[1].split()[0] for c in commands] == [
        "confirm",
        "import-site",
        "alerts",
    ]
    assert all("|| echo" in c for c in commands)


def test_daily_run_without_the_database_secret_skips_history_steps() -> None:
    confirm = _load(DAILY)["jobs"]["confirm"]
    [step] = [s for s in confirm["steps"] if s.get("name") == "Confirm"]

    assert '[ -z "$HISTORY_DATABASE_URL" ]' in step["run"]
    assert "exit 0" in step["run"].split("one_percent history")[0]


def test_publish_and_generate_are_unchanged_by_history() -> None:
    jobs = _load(DAILY)["jobs"]

    assert jobs["publish"]["needs"] == "generate"
    assert jobs["publish"]["permissions"] == {"contents": "write"}
    assert "confirm" not in _needs(jobs["generate"])


def _needs(job: dict[str, Any]) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def test_fake_runs_are_not_confirmed_in_the_history() -> None:
    confirm = _load(DAILY)["jobs"]["confirm"]
    assert "!inputs.fake" in confirm["if"]


BACKUP = WORKFLOWS / "db-backup.yml"
PURGE = WORKFLOWS / "db-purge.yml"


def _backup_job() -> dict[str, Any]:
    [job] = _load(BACKUP)["jobs"].values()
    return job


def _step_index(job: dict[str, Any], needle: str) -> int:
    matches = [i for i, step in enumerate(job["steps"]) if needle in yaml.dump(step)]
    assert matches, f"nenhum passo menciona {needle}"
    return matches[0]


def test_backup_runs_weekly_and_on_demand_without_extra_permissions() -> None:
    workflow = _load(BACKUP)

    assert set(_triggers(workflow)) == {"schedule", "workflow_dispatch"}
    assert workflow.get("permissions", {}) == {}
    assert _backup_job()["permissions"] == {"contents": "read"}
    steps = _backup_job()["steps"]
    checkouts = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")]
    assert all(step["with"]["persist-credentials"] is False for step in checkouts)


def test_backup_is_verified_before_upload() -> None:
    job = _backup_job()
    verify = job["steps"][_step_index(job, "pg_restore")]["run"]

    # Restaura num Postgres temporário (service container) e confere as contagens.
    assert "postgres" in job["services"]
    assert "pg_dump" in verify
    assert "127.0.0.1:54329" in verify
    assert "count(*)" in verify
    assert "exit 1" in verify or "exit $" in verify
    assert (
        _step_index(job, "pg_restore")
        < _step_index(job, "age -r")
        < _step_index(job, "upload-artifact")
    )


def test_backup_checks_every_table_of_the_schema() -> None:
    from one_percent.history.schema import metadata

    job = _backup_job()
    script = job["steps"][_step_index(job, "pg_restore")]["run"]
    match = re.search(r"TABLES=\"([^\"]+)\"", script)

    assert match is not None
    assert set(match.group(1).split()) == set(metadata.tables) | {"alembic_version"}


def test_backup_is_encrypted_before_upload() -> None:
    job = _backup_job()
    encrypt = job["steps"][_step_index(job, "age -r")]
    upload = job["steps"][_step_index(job, "upload-artifact")]

    assert "HISTORY_BACKUP_AGE_RECIPIENT" in encrypt["env"]["AGE_RECIPIENT"]
    assert "age -r" in encrypt["run"]
    assert "rm -f" in encrypt["run"]  # o dump sem criptografia não sobra no disco
    # Só o arquivo criptografado vai para o artefato, guardado por 90 dias.
    assert upload["with"]["path"].endswith(".age")
    assert upload["with"]["retention-days"] == 90
    assert upload["with"]["if-no-files-found"] == "error"


def test_backup_database_secret_is_scoped_to_one_step_and_never_traced() -> None:
    workflow = _load(BACKUP)

    assert "env" not in workflow
    assert "env" not in _backup_job()
    [step] = _steps_mentioning(workflow, "HISTORY_BACKUP_URL")
    assert step["env"]["HISTORY_BACKUP_URL"] == "${{ secrets.HISTORY_BACKUP_URL }}"
    scripts = _run_scripts(_backup_job())
    assert "set -x" not in scripts
    assert "set -euo pipefail" in step["run"]


def test_purge_requires_production_environment_and_the_owner_credential() -> None:
    workflow = _load(PURGE)

    assert list(_triggers(workflow)) == ["workflow_dispatch"]
    assert workflow.get("permissions", {}) == {}
    [job] = workflow["jobs"].values()
    assert job["environment"] == "production"
    assert job["permissions"] == {"contents": "read"}
    assert "refs/heads/main" in job["if"]
    assert "pip install --require-hashes -r pipeline/requirements.lock" in _run_scripts(job)
    [step] = _steps_mentioning(workflow, "HISTORY_MIGRATION_URL")
    assert step["env"]["HISTORY_DATABASE_URL"] == "${{ secrets.HISTORY_MIGRATION_URL }}"
    assert "history purge" in step["run"]
    assert "env" not in job


def _generate_step(name: str) -> dict[str, Any]:
    [step] = [s for s in _load(DAILY)["jobs"]["generate"]["steps"] if s.get("name") == name]
    return step


def test_republish_replaces_generation_without_the_api_key() -> None:
    workflow = _load(DAILY)
    republish = _generate_step("Republish stored version")
    generate = _generate_step("Generate content (up to 2 attempts)")

    assert "republish_run" in _triggers(workflow)["workflow_dispatch"]["inputs"]
    # Um ou outro: gerar (com a chave) ou republicar (sem a chave e sem chamar o LLM).
    assert "REPUBLISH_RUN == ''" in generate["if"]
    assert "REPUBLISH_RUN != ''" in republish["if"]
    assert "ANTHROPIC_API_KEY" not in yaml.dump(republish)
    assert republish["env"]["HISTORY_DATABASE_URL"] == "${{ secrets.HISTORY_DATABASE_URL }}"
    key_step = _generate_step("Require API key for real runs")
    assert "REPUBLISH_RUN == ''" in key_step["if"]


def test_republish_input_reaches_the_shell_only_as_a_quoted_variable() -> None:
    workflow = _load(DAILY)
    republish = _generate_step("Republish stored version")

    assert "${{" not in republish["run"]
    assert 'republish "$REPUBLISH_RUN"' in republish["run"]
    assert "inputs.republish_run" in workflow["env"]["REPUBLISH_RUN"]
    assert "inputs.republish_run" not in _run_scripts(workflow["jobs"]["generate"])


def _run_script(
    script: str, env: dict[str, str], shim: str = ""
) -> subprocess.CompletedProcess[str]:
    """Executa o `run:` de um passo no bash, com `shim` definindo funções no lugar dos comandos."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash não disponível")
    return subprocess.run(  # noqa: S603 - script do próprio repositório
        [bash, "-s"],
        input=f"{shim}\n{script}\n",
        env={"PATH": os.environ.get("PATH", ""), **env},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.parametrize(
    "value", ["a b", "a;rm -rf /", "$(id)", "-x", ".hidden", "a" * 81, "a`id`", "a\nb"]
)
def test_republish_run_with_an_unexpected_format_never_reaches_the_command(value: str) -> None:
    script = _generate_step("Republish stored version")["run"]

    result = _run_script(script, {"REPUBLISH_RUN": value}, shim="python() { echo PYTHON-CALLED; }")

    assert result.returncode == 2
    assert "PYTHON-CALLED" not in result.stdout
    assert "::error::republish_run inválido" in result.stdout


def test_republish_run_with_the_pipeline_id_format_reaches_the_command() -> None:
    script = _generate_step("Republish stored version")["run"]

    result = _run_script(
        script,
        {"REPUBLISH_RUN": "gh-123-1-0a1b2c3d4e5f"},
        shim='python() { echo "PYTHON-CALLED $*"; }',
    )

    assert result.returncode == 0
    assert "PYTHON-CALLED -m one_percent republish gh-123-1-0a1b2c3d4e5f" in result.stdout


@pytest.mark.parametrize(
    "query", ["?sslmode=require", "?sslmode=disable", "?x=1&sslrootcert=/tmp/x", "?sslcert=a"]
)
def test_backup_refuses_an_address_that_overrides_certificate_verification(query: str) -> None:
    job = _backup_job()
    script = job["steps"][_step_index(job, "pg_restore")]["run"]

    result = _run_script(
        script,
        {
            "HISTORY_BACKUP_URL": f"postgresql://u:p@host.example/db{query}",
            "RUNNER_TEMP": "/nonexistent",
        },
        shim="docker() { echo DOCKER-CALLED; exit 99; }",
    )

    assert result.returncode == 1
    assert "DOCKER-CALLED" not in result.stdout
    assert "::error::HISTORY_BACKUP_URL não pode trazer sslmode" in result.stdout


def test_only_the_gh_pages_publisher_keeps_the_checkout_credentials() -> None:
    kept: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in _load(path)["jobs"].items():
            for step in job["steps"]:
                if step.get("uses", "").startswith("actions/checkout@") and (
                    step.get("with", {}).get("persist-credentials") is not False
                ):
                    kept.append(f"{path.name}:{name}")

    assert kept == ["daily-content.yml:publish"]  # só ele faz push no gh-pages (SEC-016)
