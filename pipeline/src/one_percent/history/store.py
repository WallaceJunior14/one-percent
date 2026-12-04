"""Porta `HistoryStore`: onde o pipeline grava o que coletou, decidiu e publicou."""

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from one_percent.domain.published import PublishedRef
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

    def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...] | None:
        """Cards de dias confirmados com data em `[first, last]`; `None` se não foi possível ler.

        Tem o título original de cada card: o do item de origem, ou o do card se o dia foi
        importado do site.
        """
        ...


class NullHistoryStore:
    """Histórico desligado, indisponível ou execução `--fake`: não grava nada."""

    def begin_run(self, run: RunStart) -> None:
        return None

    def finish_run(self, run: RunStart, outcome: RunOutcome) -> None:
        return None

    def list_runs(self) -> tuple[StoredRun, ...]:
        return ()

    def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...] | None:
        return ()


class InMemoryHistoryStore:
    """Versão em memória: serve aos testes e define o contrato que o Postgres também cumpre."""

    def __init__(self, published: Sequence[PublishedRef] = ()) -> None:
        self._starts: dict[str, RunStart] = {}
        self._outcomes: dict[str, RunOutcome] = {}
        self._published = tuple(published)
        self.published_queries = 0
        """Quantas vezes a comparação consultou os cards publicados; serve aos testes."""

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

    def published_since(self, first: date, last: date) -> tuple[PublishedRef, ...] | None:
        """Só devolve o que o teste informou: dias gravados aqui não contam como confirmados."""
        self.published_queries += 1
        return tuple(ref for ref in self._published if first <= ref.content_date <= last)

    def outcome(self, external_id: str) -> RunOutcome | None:
        """O resultado gravado; só existe na versão em memória, para os testes."""
        return self._outcomes.get(external_id)
