"""Porta `HistoryStore`: onde o pipeline grava o que coletou, decidiu e publicou."""

from typing import Protocol

from one_percent.history.records import RunOutcome, RunStart, StoredRun


class HistoryStore(Protocol):
    def begin_run(self, run: RunStart) -> None:
        """Registra o início. Repetir com o mesmo `external_id` não cria outra execução."""
        ...

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        """Grava o resultado de uma vez. Cria o início se ele não foi gravado; repetir não muda
        nada."""
        ...

    def list_runs(self) -> tuple[StoredRun, ...]:
        """Execuções gravadas; as que começaram e não terminaram aparecem como `interrupted`."""
        ...


class NullHistoryStore:
    """Histórico desligado, indisponível ou execução `--fake`: não grava nada."""

    def begin_run(self, run: RunStart) -> None:
        return None

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        return None

    def list_runs(self) -> tuple[StoredRun, ...]:
        return ()


class InMemoryHistoryStore:
    """Versão em memória: serve aos testes e define o contrato que o Postgres também cumpre."""

    def __init__(self) -> None:
        self._starts: dict[str, RunStart] = {}
        self._outcomes: dict[str, RunOutcome] = {}

    def begin_run(self, run: RunStart) -> None:
        self._starts.setdefault(run.external_id, run)

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        self._starts.setdefault(run.external_id, run)
        self._outcomes.setdefault(run.external_id, outcome)

    def list_runs(self) -> tuple[StoredRun, ...]:
        return tuple(
            StoredRun(
                external_id,
                self._outcomes[external_id].status
                if external_id in self._outcomes
                else "interrupted",
                self._outcomes[external_id].reason if external_id in self._outcomes else None,
            )
            for external_id in self._starts
        )

    def outcome(self, external_id: str) -> RunOutcome | None:
        """O resultado gravado; só existe na versão em memória, para os testes."""
        return self._outcomes.get(external_id)
