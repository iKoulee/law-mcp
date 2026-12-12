"""Stažení textů aktů EU z Cellaru: balíky Formexu 4 (zip) podle čísla CELEX.

Cellar vydá balík přes content negotiation: na dokument podle CELEX s hlavičkami
formátu a jazyka odpoví přesměrováním na zip. Balík datovaného dokumentu (text
v Úředním věstníku, konsolidované znění k jednomu dni) se nemění, proto se
stáhne jednou do cache a příště se čte odtud.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from http import HTTPStatus
from pathlib import Path

from eurlex_model import require_celex
from http_download import DownloadError, Opener, save_response

FORMEX_BASE_URL = "https://publications.europa.eu/resource/celex/"
FORMEX_PACKAGE = "application/zip;mtype=fmx4"
CZECH = "ces"
TIMEOUT_SECONDS = 60
# Balíky aktů ze seznamu mají desítky až stovky kB; větší balík je chyba, ne akt.
MAX_PACKAGE_BYTES = 50 * 1024 * 1024
_PACKAGE_SUFFIX = ".zip"
# 404: Cellar dokument nezná nebo nemá český Formex; 406: dokument nemá české
# jazykové znění (ověřeno na konsolidovaném znění 02022L2555-20221227).
_UNAVAILABLE = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.NOT_ACCEPTABLE})


class FormexUnavailableError(LookupError):
    """Cellar dokument v českém Formexu nemá (nebo dokument nezná)."""


class FormexDownloader:
    """Stahuje balíky Formexu do cache `<celex>.zip`."""

    def __init__(
        self, opener: Opener, cache: Path, max_package_bytes: int = MAX_PACKAGE_BYTES
    ) -> None:
        self._opener = opener
        self._cache = cache
        self._max_package_bytes = max_package_bytes

    def package(self, celex: str) -> Path:
        """Cesta k balíku Formexu dokumentu; stáhne ho, není-li v cache."""
        target = self._cache / (require_celex(celex) + _PACKAGE_SUFFIX)
        if target.exists():
            return target
        self._cache.mkdir(parents=True, exist_ok=True)
        self._download(celex, target)
        return target

    def _download(self, celex: str, target: Path) -> None:
        try:
            with self._opener(_request(celex), timeout=TIMEOUT_SECONDS) as response:
                save_response(response, target, self._max_package_bytes)
        except urllib.error.HTTPError as error:
            if error.code in _UNAVAILABLE:
                raise FormexUnavailableError(f"{celex}: Cellar nemá český Formex.") from error
            raise DownloadError(
                f"{celex}: Cellar odpověděl {error.code} {error.reason}."
            ) from error
        except OSError as error:
            # Nedostupný server, vypršení spojení i chyba zápisu (URLError je OSError).
            raise DownloadError(f"{celex}: {error}") from error


def _request(celex: str) -> urllib.request.Request:
    return urllib.request.Request(
        FORMEX_BASE_URL + celex,
        headers={"Accept": FORMEX_PACKAGE, "Accept-Language": CZECH},
    )
