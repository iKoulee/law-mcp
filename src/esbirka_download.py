"""Stažení hromadných dumpů e-Sbírky (otevřená data, CC0, generovaná každou noc)."""

from __future__ import annotations

import email.utils
import os
import shutil
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

DUMP_BASE_URL = "https://opendata.eselpoint.gov.cz/datove-sady-esbirka/"
# Dump o stovkách MB se stahuje minuty; vypršet má jen spojení, které nic neposílá.
TIMEOUT_SECONDS = 60
PARTIAL_SUFFIX = ".part"


class DownloadError(RuntimeError):
    """Dump se nepodařilo stáhnout celý; předchozí stažený dump zůstal."""


@dataclass
class DownloadSummary:
    """Které dumpy se stáhly a které server od minulého stažení nezměnil."""

    downloaded: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)


class DumpResponse(Protocol):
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

    def __call__(self, request: urllib.request.Request, /, *, timeout: float) -> DumpResponse: ...


def download_dumps(directory: Path, names: Sequence[str], opener: Opener) -> DownloadSummary:
    """Stáhne dumpy `names` do `directory`; dump, který se od minula nezměnil, nechá být.

    Dump se stahuje vedle do `<název>.part` a na místo předchozího se přesune, až když
    dorazil celý, takže přerušené stažení předchozí dump nepoškodí. Stažený dump nese
    čas poslední změny ze serveru, podle kterého se příště ptá, jestli je novější.
    """
    directory.mkdir(parents=True, exist_ok=True)
    summary = DownloadSummary()
    for name in names:
        if _download(name, directory / name, opener):
            summary.downloaded.append(name)
        else:
            summary.unchanged.append(name)
    return summary


def _download(name: str, target: Path, opener: Opener) -> bool:
    """Stáhne dump na místo `target`; vrátí False, když se od uloženého nezměnil."""
    partial = target.with_name(target.name + PARTIAL_SUFFIX)
    try:
        with opener(_request(name, target), timeout=TIMEOUT_SECONDS) as response:
            with partial.open("wb") as file:
                shutil.copyfileobj(response, file)
            _require_complete(name, partial, response.headers)
            _keep_modification_time(partial, response.headers)
        os.replace(partial, target)
    except urllib.error.HTTPError as error:
        if error.code == HTTPStatus.NOT_MODIFIED:
            return False
        raise DownloadError(f"{name}: server odpověděl {error.code} {error.reason}.") from error
    except OSError as error:
        # Nedostupný server, vypršení spojení i chyba zápisu (URLError je OSError).
        raise DownloadError(f"{name}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)
    return True


def _request(name: str, target: Path) -> urllib.request.Request:
    request = urllib.request.Request(DUMP_BASE_URL + name)
    if target.exists():
        modified = email.utils.formatdate(target.stat().st_mtime, usegmt=True)
        request.add_header("If-Modified-Since", modified)
    return request


def _keep_modification_time(partial: Path, headers: Message) -> None:
    last_modified = headers.get("Last-Modified")
    if last_modified is None:
        return
    timestamp = email.utils.parsedate_to_datetime(last_modified).timestamp()
    os.utime(partial, (timestamp, timestamp))


def _require_complete(name: str, partial: Path, headers: Message) -> None:
    expected = headers.get("Content-Length")
    received = partial.stat().st_size
    if expected is not None and received != int(expected):
        raise DownloadError(f"{name}: staženo {received} z {expected} bajtů.")
