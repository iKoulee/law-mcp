"""
Prvotní naplnění i měsíční aktualizace databáze z e-Sbírky a z EUR-Lexu jedním příkazem.

Stáhne dumpy 001, 002, 003, 004, 007 a 008 (jen ty, které se od minula změnily), složí
z nich znění v rozsahu (esbirka_load.py import a chunk), katalog všech aktů
(esbirka_load.py acts), načte akty EU ze seznamu z Cellaru (eurlex_load.py)
a zaindexuje soubory chunků obou zdrojů (indexer.py s katalogy obou zdrojů).
Chyba kteréhokoli kroku zastaví aktualizaci dřív, než začne indexer.
Nová databáze se založí; existující se aktualizuje, takže prvotní naplnění
a měsíční aktualizace jsou týž příkaz.

Vedle znění účinných dnes a budoucích se indexuje historie: minulá znění účinná
v některý den od --history-from (výchozí DEFAULT_HISTORY_FROM), s --repealed-acts
i znění aktů zrušených do dneška. Dřívější začátek nebo zrušené akty se doplní
dalším během; znění, která rozsah opustí, v databázi zůstanou, dokud se nepostaví
znovu (--recreate).

Pracovní adresář (--work) drží dumpy, úložiště fragmentů, soubory chunků
a katalogy mezi běhy:
    <work>/dumps/  <work>/fragments.sqlite  <work>/chunks/  <work>/catalog.json  <work>/acts.json
    <work>/eurlex/ (formex/, chunks/, catalog.json, acts.json)

Použití:
    python src/law_update.py --work esbirka --db ./law_db
    python src/law_update.py --device cuda                # indexování na GPU
    python src/law_update.py --no-download                # dumpy už jsou v <work>/dumps
    python src/law_update.py --no-eurlex                  # bez Cellaru; akty EU v databázi zůstanou
    python src/law_update.py --history-from 2014-01-01 --repealed-acts  # delší historie
    python src/law_update.py --history-from 2024-01-01 --recreate       # kratší, postaví znovu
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
from typing import NoReturn, Protocol

import esbirka_load
import eurlex_load
import indexer
from esbirka_act_dump import ACTS_DUMP, AMENDMENT_LINKS_DUMP
from esbirka_download import download_dumps
from esbirka_load import NODES_DUMP, TEXTS_DUMP
from esbirka_reference_dump import REFERENCES_DUMP
from esbirka_scope import DEFAULT_HISTORY_FROM
from esbirka_version_dump import VERSIONS_DUMP
from eurlex_load import EurlexWork
from http_download import DownloadError, Opener
from sparql_client import SparqlClient

DUMPS = (
    VERSIONS_DUMP,
    ACTS_DUMP,
    NODES_DUMP,
    TEXTS_DUMP,
    AMENDMENT_LINKS_DUMP,
    REFERENCES_DUMP,
)
DEFAULT_WORK = Path("esbirka")
DEFAULT_DB = Path(os.getenv("LAW_DB_PATH", "./law_db"))


@dataclass(frozen=True)
class Connections:
    """Odkud aktualizace čte data; testy je nahradí.

    Bez klienta Cellaru a openeru Formexu si je `eurlex_load` sestaví sám
    (s pauzou mezi požadavky).
    """

    dumps: Opener = urllib.request.urlopen
    cellar: SparqlClient | None = None
    formex: Opener | None = None


class IndexedSource(Protocol):
    """Co zdroj předá indexeru: soubory chunků, katalog znění a katalog aktů."""

    @property
    def catalog(self) -> Path: ...

    @property
    def acts(self) -> Path: ...

    def chunk_files(self) -> list[Path]: ...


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

    @property
    def eurlex(self) -> EurlexWork:
        return EurlexWork(self.root / "eurlex")

    def chunk_files(self) -> list[Path]:
        return sorted(self.chunks.glob("*.json"))


def main(
    arguments: Sequence[str] | None = None,
    connections: Connections | None = None,
    today: date | None = None,
) -> None:
    args = _parser().parse_args(arguments)
    if args.history_from is None and args.repealed_acts:
        _fail("Zrušené akty se indexují jen do historie: --repealed-acts nejde s --no-history.")
    connections = connections or Connections()
    work = WorkDirectory(args.work)
    if args.download:
        _download(work.dumps, connections.dumps)
    day = today or date.today()
    _compose(work, _history_options(args), day)
    if args.eurlex:
        _compose_eurlex(work.eurlex, args, connections, day)
    _index(work, args)


def _compose(work: WorkDirectory, history: list[str], day: date) -> None:
    """Znění v rozsahu jako soubory chunků, katalog vyhlášených znění a katalog aktů."""
    store, chunks = str(work.store), str(work.chunks)
    esbirka_load.main(["import", str(work.dumps), "--store", store, *history], today=day)
    esbirka_load.main(
        ["chunk", "--store", store, "--output", chunks, "--catalog", str(work.catalog)],
        today=day,
    )
    esbirka_load.main(["acts", str(work.dumps), "--output", str(work.acts)], today=day)


def _compose_eurlex(
    work: EurlexWork, args: argparse.Namespace, connections: Connections, day: date
) -> None:
    """Akty EU ze seznamu jako soubory chunků a jejich katalogy (eurlex_load.py)."""
    eurlex_load.main(
        ["--work", str(work.root), *_option("--acts", args.eurlex_acts)],
        client=connections.cellar,
        opener=connections.formex,
        today=day,
    )


def _index(work: WorkDirectory, args: argparse.Namespace) -> None:
    if not work.chunk_files():
        _fail(f"Žádné znění nemá soubor chunků v {work.chunks}, není co indexovat.")
    sources: list[IndexedSource] = [work, work.eurlex] if args.eurlex else [work]
    indexer.main(
        [
            *(str(path) for source in sources for path in source.chunk_files()),
            *("--db", str(args.db)),
            *_catalog_options(sources),
            *("--allow-withdrawals", str(args.allow_withdrawals)),
            *_device(args.device),
            *(["--recreate"] if args.recreate else []),
        ]
    )


def _history_options(args: argparse.Namespace) -> list[str]:
    """Volby historie pro `esbirka_load.py import`."""
    if args.history_from is None:
        return ["--no-history"]
    repealed = ["--repealed-acts"] if args.repealed_acts else []
    return ["--history-from", args.history_from.isoformat(), *repealed]


def _catalog_options(sources: Sequence[IndexedSource]) -> list[str]:
    return [
        option
        for source in sources
        for option in ("--catalog", str(source.catalog), "--acts", str(source.acts))
    ]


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
    return _option("--device", device)


def _option(name: str, value: object | None) -> list[str]:
    return [name, str(value)] if value is not None else []


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Naplň nebo aktualizuj databázi z hromadných dumpů e-Sbírky a z EUR-Lexu."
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
        help="Nestahuj dumpy, použij ty, které už jsou v <work>/dumps (Cellar se ptá dál)",
    )
    ap.add_argument(
        "--no-eurlex",
        dest="eurlex",
        action="store_false",
        help="Vynech akty EU; jejich znění v databázi zůstanou, jak jsou",
    )
    ap.add_argument(
        "--eurlex-acts",
        type=Path,
        metavar="SOUBOR",
        help="Seznam aktů EU (výchozí: eurlex_acts.toml v repozitáři)",
    )
    ap.add_argument(
        "--allow-withdrawals",
        type=int,
        default=0,
        metavar="POČET",
        help="Kolik znění smí katalog smazat nad meze neúplného katalogu (viz indexer.py)",
    )
    history = ap.add_mutually_exclusive_group()
    history.add_argument(
        "--history-from",
        type=date.fromisoformat,
        default=DEFAULT_HISTORY_FROM,
        metavar="DEN",
        help="Indexuj i minulá znění účinná v některý den od tohoto "
        f"(výchozí: {DEFAULT_HISTORY_FROM.isoformat()}); dřívější den historii doplní",
    )
    history.add_argument(
        "--no-history",
        dest="history_from",
        action="store_const",
        const=None,
        help="Indexuj jen znění účinná dnes a budoucí",
    )
    ap.add_argument(
        "--repealed-acts",
        action="store_true",
        help="Indexuj do historie i znění aktů zrušených do dneška",
    )
    ap.add_argument(
        "--recreate",
        action="store_true",
        help="Postav databázi znovu (smaže ji a spočítá všechny vektory; jinak se jen doplní). "
        "Potřeba jen pro pozdější začátek historie nebo bez zrušených aktů",
    )
    ap.add_argument(
        "--device",
        help="Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)",
    )
    return ap


if __name__ == "__main__":
    main()
