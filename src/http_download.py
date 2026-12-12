"""Stahování přes HTTP: rozhraní pro otevření požadavku a bezpečné uložení odpovědi."""

from __future__ import annotations

import email.utils
import os
import time
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Protocol, Self

PARTIAL_SUFFIX = ".part"
_BLOCK_SIZE = 1024 * 1024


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


class PacedOpener:
    """Opener, který mezi požadavky na server počká, jak server žádá; před prvním ne."""

    def __init__(
        self, opener: Opener, pause_seconds: float, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._opener = opener
        self._pause_seconds = pause_seconds
        self._sleep = sleep
        self._has_requested = False

    def __call__(self, request: urllib.request.Request, /, *, timeout: float) -> HttpResponse:
        if self._has_requested:
            self._sleep(self._pause_seconds)
        self._has_requested = True
        return self._opener(request, timeout=timeout)


def save_response(response: HttpResponse, target: Path, max_bytes: int | None = None) -> None:
    """Uloží tělo odpovědi do `target` a nechá mu čas poslední změny ze serveru.

    Tělo se zapisuje vedle do `<název>.part` a na místo `target` se přesune, až když
    dorazilo celé podle `Content-Length`, takže přerušený přenos předchozí soubor
    nepoškodí. Tělo delší než `max_bytes` se nedočte a nic po něm nezůstane.
    Chyby zápisu (`OSError`) nechává volajícímu.
    """
    partial = target.with_name(target.name + PARTIAL_SUFFIX)
    try:
        with partial.open("wb") as file:
            _copy(response, file, target.name, max_bytes)
        _require_complete(target.name, partial, response.headers)
        _keep_modification_time(partial, response.headers)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def _copy(response: HttpResponse, file: BinaryIO, name: str, max_bytes: int | None) -> None:
    copied = 0
    while block := response.read(_BLOCK_SIZE):
        copied += len(block)
        if max_bytes is not None and copied > max_bytes:
            raise DownloadError(f"{name}: víc než {max_bytes} bajtů.")
        file.write(block)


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
