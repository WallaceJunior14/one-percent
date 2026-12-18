"""Criação do engine do histórico a partir do endereço do banco."""

import atexit
import math
import shutil
import tempfile
from functools import cache
from pathlib import Path
from typing import Any

import certifi
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

DRIVER = "postgresql+psycopg"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@cache
def ca_bundle() -> str:
    """Autoridades certificadoras num caminho que o libpq abre.

    No Windows, o libpq não encontra arquivos em caminhos com acento.
    """
    path = certifi.where()
    if path.isascii():
        return path
    directory = tempfile.mkdtemp(prefix="one-percent-")
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    copy = Path(directory) / "cacert.pem"
    shutil.copy(path, copy)
    return str(copy)


def connection_arguments(
    host: str | None, connect_timeout: float | None, statement_timeout: float | None
) -> dict[str, Any]:
    """Argumentos do psycopg: limites de tempo e TLS com verificação fora da máquina local."""
    arguments: dict[str, Any] = {}
    if connect_timeout is not None:
        arguments["connect_timeout"] = max(1, math.ceil(connect_timeout))
    if statement_timeout is not None:
        milliseconds = max(1, int(statement_timeout * 1000))
        arguments["options"] = (
            f"-c statement_timeout={milliseconds} -c lock_timeout={milliseconds} "
            f"-c idle_in_transaction_session_timeout={milliseconds}"
        )
        # O servidor só corta o que ele ouve: se os pacotes somem depois de conectar, quem
        # desiste é o cliente (tempo sem confirmação e sondas de conexão ociosa).
        arguments["tcp_user_timeout"] = milliseconds
        arguments["keepalives"] = 1
        arguments["keepalives_idle"] = 10
        arguments["keepalives_interval"] = 5
        arguments["keepalives_count"] = 3
    if host not in LOCAL_HOSTS:
        # Verifica o certificado do servidor, não só cifra. O pacote do certifi funciona igual no
        # Linux e no Windows; `sslrootcert=system` falha com o libpq do psycopg binário.
        arguments["sslmode"] = "verify-full"
        arguments["sslrootcert"] = ca_bundle()
    return arguments


def create_history_engine(
    url: str, *, connect_timeout: float | None = None, statement_timeout: float | None = None
) -> Engine:
    """Aceita `postgresql://...` e usa o psycopg 3, o único driver instalado.

    Não mantém conexões em espera: cada operação abre e fecha a sua.
    """
    parsed = make_url(url)
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername=DRIVER)
    return create_engine(
        parsed,
        poolclass=NullPool,
        connect_args=connection_arguments(parsed.host, connect_timeout, statement_timeout),
    )
