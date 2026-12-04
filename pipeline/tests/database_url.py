"""Lê o endereço do banco de testes, somente de `TEST_DATABASE_URL`, e recusa hosts não locais.

Os testes nunca usam `HISTORY_DATABASE_URL` (produção): um engano de ambiente não pode
chegar ao banco real.
"""

from collections.abc import Mapping

from sqlalchemy.engine import make_url

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
VARIABLE = "TEST_DATABASE_URL"


class MissingTestDatabaseError(RuntimeError):
    """No CI, a falta do banco de testes é falha, não motivo para pular."""


class UnsafeTestDatabaseError(RuntimeError):
    """O endereço aponta para um host que não é a máquina local."""


def read_test_database_url(environ: Mapping[str, str]) -> str | None:
    url = environ.get(VARIABLE)
    if not url:
        if environ.get("CI", "").lower() == "true":
            raise MissingTestDatabaseError(f"{VARIABLE} é obrigatória no CI")
        return None
    host = make_url(url).host
    if host not in LOCAL_HOSTS:
        # A mensagem não repete o endereço: ele pode conter senha.
        raise UnsafeTestDatabaseError(f"{VARIABLE} precisa apontar para o host local")
    return url
