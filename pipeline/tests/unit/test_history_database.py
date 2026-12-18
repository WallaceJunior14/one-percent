from pathlib import Path

import certifi
import pytest

from one_percent.history import database
from one_percent.history.database import connection_arguments


def test_remote_host_verifies_the_certificate_with_the_certifi_bundle() -> None:
    arguments = connection_arguments("ep-x.neon.tech", connect_timeout=10, statement_timeout=60)

    assert arguments["sslmode"] == "verify-full"
    assert arguments["sslrootcert"] == database.ca_bundle()
    assert arguments["connect_timeout"] == 10
    assert "statement_timeout=60000" in arguments["options"]


def test_a_silent_server_is_cut_by_the_client_too() -> None:
    arguments = connection_arguments("127.0.0.1", connect_timeout=5, statement_timeout=60)

    # Se os pacotes são descartados, o `statement_timeout` do servidor não é ouvido.
    assert arguments["tcp_user_timeout"] == 60_000
    assert arguments["keepalives"] == 1
    assert arguments["keepalives_idle"] <= 30


def test_local_host_does_not_force_tls() -> None:
    arguments = connection_arguments("127.0.0.1", connect_timeout=None, statement_timeout=None)

    assert arguments == {}


def test_ca_bundle_in_a_non_ascii_path_is_copied_to_one_libpq_can_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "Programação" / "cacert.pem"
    source.parent.mkdir()
    source.write_text("bundle", encoding="ascii")
    monkeypatch.setattr(certifi, "where", lambda: str(source))
    database.ca_bundle.cache_clear()
    try:
        path = database.ca_bundle()
        assert path.isascii()
        assert Path(path).read_text(encoding="ascii") == "bundle"
    finally:
        database.ca_bundle.cache_clear()
