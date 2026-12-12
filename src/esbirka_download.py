"""Stažení hromadných dumpů e-Sbírky (otevřená data, CC0, generovaná každou noc)."""

from __future__ import annotations

import email.utils
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path

from http_download import DownloadError, Opener, save_response

DUMP_BASE_URL = "https://opendata.eselpoint.gov.cz/datove-sady-esbirka/"
# Dump o stovkách MB se stahuje minuty; vypršet má jen spojení, které nic neposílá.
TIMEOUT_SECONDS = 60


@dataclass
class DownloadSummary:
    """Které dumpy se stáhly a které server od minulého stažení nezměnil."""

    downloaded: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)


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
    try:
        with opener(_request(name, target), timeout=TIMEOUT_SECONDS) as response:
            save_response(response, target)
    except urllib.error.HTTPError as error:
        if error.code == HTTPStatus.NOT_MODIFIED:
            return False
        raise DownloadError(f"{name}: server odpověděl {error.code} {error.reason}.") from error
    except OSError as error:
        # Nedostupný server, vypršení spojení i chyba zápisu (URLError je OSError).
        raise DownloadError(f"{name}: {error}") from error
    return True


def _request(name: str, target: Path) -> urllib.request.Request:
    request = urllib.request.Request(DUMP_BASE_URL + name)
    if target.exists():
        modified = email.utils.formatdate(target.stat().st_mtime, usegmt=True)
        request.add_header("If-Modified-Since", modified)
    return request
