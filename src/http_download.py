"""Stahování přes HTTP: rozhraní pro otevření požadavku a bezpečné uložení odpovědi."""

from __future__ import annotations

import email.utils
import os
import shutil
import urllib.request
from email.message import Message
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

PARTIAL_SUFFIX = ".part"


class DownloadError(RuntimeError):
    """Soubor se nepodařilo stáhnout celý; předchozí stažený soubor zůstal."""


class HttpResponse(Protocol):
    """Odpověď serveru, jak ji vrací `urllib.request.urlopen`."""

    headers: Message

    def read(self, size: int = -1, /) -> bytes: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
        /,
    ) -> None: ...


class Opener(Protocol):
    """Otevře požadavek jako `urllib.request.urlopen`; neúspěšný stav vyhodí `HTTPError`."""

    def __call__(self, request: urllib.request.Request, /, *, timeout: float) -> HttpResponse: ...


def save_response(response: HttpResponse, target: Path) -> None:
    """Uloží tělo odpovědi do `target` a nechá mu čas poslední změny ze serveru.

    Tělo se zapisuje vedle do `<název>.part` a na místo `target` se přesune, až když
    dorazilo celé podle `Content-Length`, takže přerušený přenos předchozí soubor
    nepoškodí. Chyby zápisu (`OSError`) nechává volajícímu.
    """
    partial = target.with_name(target.name + PARTIAL_SUFFIX)
    try:
        with partial.open("wb") as file:
            shutil.copyfileobj(response, file)
        _require_complete(target.name, partial, response.headers)
        _keep_modification_time(partial, response.headers)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def _require_complete(name: str, partial: Path, headers: Message) -> None:
    expected = headers.get("Content-Length")
    received = partial.stat().st_size
    if expected is not None and received != int(expected):
        raise DownloadError(f"{name}: staženo {received} z {expected} bajtů.")


def _keep_modification_time(partial: Path, headers: Message) -> None:
    last_modified = headers.get("Last-Modified")
    if last_modified is None:
        return
    timestamp = email.utils.parsedate_to_datetime(last_modified).timestamp()
    os.utime(partial, (timestamp, timestamp))
