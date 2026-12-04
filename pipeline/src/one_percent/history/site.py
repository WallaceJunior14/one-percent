"""Leitura do site público (GitHub Pages): `latest.json` e `daily/AAAA-MM-DD.json`."""

import time
from collections.abc import Callable
from typing import Protocol

import httpx

DEFAULT_SITE_URL = "https://wallacejunior14.github.io/one-percent/"
"""O mesmo `contentBaseUrl` do app (app/app.json); o workflow passa o do próprio repositório."""
MAX_BYTES = 5_000_000
TIMEOUT_SECONDS = 20.0


class SiteError(RuntimeError):
    """Falha ao ler o site. A mensagem nunca traz o endereço."""


class SiteClient:
    def __init__(
        self,
        base_url: str,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        # Sem a barra final, o httpx descartaria o último trecho do caminho.
        self._base = base_url if base_url.endswith("/") else base_url + "/"
        self._client = client or httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True)
        self._clock = clock

    def get(self, path: str) -> bytes | None:
        """Os bytes do arquivo, ou None se ele não existe (404, normal para dias já apagados).

        Um parâmetro novo a cada leitura e `no-cache` evitam que o CDN devolva a cópia antiga.
        """
        try:
            response = self._client.get(
                self._base + path,
                params={"cb": str(int(self._clock()))},
                headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
            )
        except httpx.HTTPError as error:
            raise SiteError(f"falha de rede ao ler {path} ({type(error).__name__})") from None
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise SiteError(f"o site respondeu HTTP {response.status_code} para {path}")
        if len(response.content) > MAX_BYTES:
            raise SiteError(f"{path} é grande demais")
        return response.content


def read_latest(site: "SiteReader") -> bytes | None:
    """O `latest.json` atual; None se não foi possível lê-lo (a confirmação tenta de novo)."""
    try:
        return site.get("latest.json")
    except SiteError:
        return None


class SiteReader(Protocol):
    def get(self, path: str) -> bytes | None: ...
