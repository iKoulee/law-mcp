"""
Prvotní naplnění i měsíční aktualizace databáze z hromadných dumpů e-Sbírky jedním příkazem.

Stáhne dumpy 001, 002, 003, 004 a 007 (jen ty, které se od minula změnily), složí
z nich znění v rozsahu (esbirka_load.py import a chunk), katalog všech aktů
(esbirka_load.py acts) a zaindexuje soubory chunků (indexer.py s katalogy).
Nová databáze se založí; existující se aktualizuje, takže prvotní naplnění
a měsíční aktualizace jsou týž příkaz.

Pracovní adresář (--work) drží dumpy, úložiště fragmentů, soubory chunků
a katalogy mezi běhy:
    <work>/dumps/  <work>/fragments.sqlite  <work>/chunks/  <work>/catalog.json  <work>/acts.json

Použití:
    python src/law_update.py --work esbirka --db ./law_db
    python src/law_update.py --device cuda                # indexování na GPU
    python src/law_update.py --no-download                # dumpy už jsou v <work>/dumps
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import NoReturn

import esbirka_load
import indexer
from esbirka_act_dump import ACTS_DUMP, AMENDMENT_LINKS_DUMP
from esbirka_download import download_dumps
from esbirka_load import NODES_DUMP, TEXTS_DUMP, VERSIONS_DUMP
from http_download import DownloadError, Opener

DUMPS = (VERSIONS_DUMP, ACTS_DUMP, NODES_DUMP, TEXTS_DUMP, AMENDMENT_LINKS_DUMP)
DEFAULT_WORK = Path("esbirka")
DEFAULT_DB = Path(os.getenv("LAW_DB_PATH", "./law_db"))


@dataclass(frozen=True)
class WorkDirectory:
    """Kde aktualizace drží mezivýsledky mezi běhy."""

    root: Path

    @property
    def dumps(self) -> Path:
        return self.root / "dumps"

    @property
    def store(self) -> Path:
        return self.root / "fragments.sqlite"

    @property
    def chunks(self) -> Path:
        return self.root / "chunks"

    @property
    def catalog(self) -> Path:
        return self.root / "catalog.json"

    @property
    def acts(self) -> Path:
        return self.root / "acts.json"

    def chunk_files(self) -> list[Path]:
        return sorted(self.chunks.glob("*.json"))


def main(
    arguments: Sequence[str] | None = None,
    opener: Opener = urllib.request.urlopen,
    today: date | None = None,
) -> None:
    args = _parser().parse_args(arguments)
    work = WorkDirectory(args.work)
    if args.download:
        _download(work.dumps, opener)
    _compose(work, today or date.today())
    _index(work, args)


def _compose(work: WorkDirectory, day: date) -> None:
    """Znění v rozsahu jako soubory chunků, katalog vyhlášených znění a katalog aktů."""
    store, chunks = str(work.store), str(work.chunks)
    esbirka_load.main(["import", str(work.dumps), "--store", store], today=day)
    esbirka_load.main(
        ["chunk", "--store", store, "--output", chunks, "--catalog", str(work.catalog)],
        today=day,
    )
    esbirka_load.main(["acts", str(work.dumps), "--output", str(work.acts)], today=day)


def _index(work: WorkDirectory, args: argparse.Namespace) -> None:
    chunk_files = work.chunk_files()
    if not chunk_files:
        _fail(f"Žádné znění nemá soubor chunků v {work.chunks}, není co indexovat.")
    indexer.main(
        [
            *(str(path) for path in chunk_files),
            *("--db", str(args.db)),
            *("--catalog", str(work.catalog), "--acts", str(work.acts)),
            *("--allow-withdrawals", str(args.allow_withdrawals)),
            *_device(args.device),
        ]
    )


def _download(directory: Path, opener: Opener) -> None:
    try:
        summary = download_dumps(directory, DUMPS, opener)
    except DownloadError as error:
        _fail(str(error))
    print(f"Stažené dumpy: {', '.join(summary.downloaded) or 'žádný'}")
    print(f"Nezměněné dumpy: {', '.join(summary.unchanged) or 'žádný'}")


def _fail(message: str) -> NoReturn:
    print(f"Chyba: {message}", file=sys.stderr)
    sys.exit(1)


def _device(device: str | None) -> list[str]:
    return ["--device", device] if device else []


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Naplň nebo aktualizuj databázi z hromadných dumpů e-Sbírky."
    )
    ap.add_argument(
        "--work",
        type=Path,
        default=DEFAULT_WORK,
        help=f"Pracovní adresář s dumpy, úložištěm a soubory chunků (výchozí: {DEFAULT_WORK})",
    )
    ap.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help=f"Adresář databáze (výchozí: LAW_DB_PATH nebo ./law_db, nyní {DEFAULT_DB})",
    )
    ap.add_argument(
        "--no-download",
        dest="download",
        action="store_false",
        help="Nestahuj dumpy, použij ty, které už jsou v <work>/dumps",
    )
    ap.add_argument(
        "--allow-withdrawals",
        type=int,
        default=0,
        metavar="POČET",
        help="Kolik znění smí katalog smazat nad meze neúplného katalogu (viz indexer.py)",
    )
    ap.add_argument(
        "--device",
        help="Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)",
    )
    return ap


if __name__ == "__main__":
    main()
