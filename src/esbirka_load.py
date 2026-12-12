"""
Prvotní naplnění z hromadných dumpů e-Sbírky.

Krok `import` vybere z dumpu 001 znění v rozsahu (`esbirka_scope`) a do
úložiště fragmentů uloží jejich uzly z dumpu 003 a texty z dumpu 004.
Krok `chunk` složí z každého uloženého znění soubor chunků ve formátu 2,
stejný, jaký píše `chunker_esbirka.py` ze SPARQL endpointu; indexuje se
pak `indexer.py`. Krok `acts` zapíše z dumpů 002 a 007 katalog všech aktů
a jejich novel, který indexer přenese do metadat (`--acts`).

Použití:
  uv run python src/esbirka_load.py import DUMPS --store esbirka/fragments.sqlite
  uv run python src/esbirka_load.py chunk --store esbirka/fragments.sqlite --output esbirka/chunks
  uv run python src/esbirka_load.py acts DUMPS --output esbirka/acts.json
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import NoReturn, Protocol

from act_catalog import write_act_catalog
from chunk import DuplicateChunkIdError
from chunk_file import write_chunk_file
from chunker_esbirka import (
    DEFAULT_CORRECTIONS_DIR,
    build_chunks,
    chunk_file,
    report_corrections,
    version_source,
)
from esbirka_act_dump import ACTS_DUMP, AMENDMENT_LINKS_DUMP, act_catalog_from_dumps
from esbirka_corrections import (
    Correction,
    CorrectionError,
    Outcome,
    TomlCorrections,
    review_corrections,
)
from esbirka_dump import iter_dump_items, open_dump
from esbirka_fragment_dump import DumpNode, DumpText, node_from_item, text_from_item
from esbirka_fragment_store import MissingStoreError, SelectedVersion, SqliteFragmentStore
from esbirka_fragments import EmptyVersionError
from esbirka_model import (
    JURISDICTION,
    SOURCE_SYSTEM,
    EsbirkaChunk,
    Fragment,
    Version,
    describe_act,
    eli_id,
)
from esbirka_scope import published_versions, select_versions
from esbirka_version_dump import VersionRecord, version_record_from_item
from unit_splitting import MAX_CHUNK_CHARS
from version_catalog import Validity, VersionCatalog, write_catalog

VERSIONS_DUMP = "001PravniAktZneni.json.gz"
NODES_DUMP = "003PravniAktZneniFragment.json.gz"
TEXTS_DUMP = "004PravniAktFragment.json.gz"


class MissingDumpError(FileNotFoundError):
    """Některý z dumpů chybí."""


@dataclass(frozen=True)
class DumpFiles:
    """Stažené dumpy, ze kterých se skládají znění."""

    versions: Path  # 001: znění a jejich účinnost
    nodes: Path  # 003: uzly stromů znění
    texts: Path  # 004: texty fragmentů

    @classmethod
    def in_directory(cls, directory: Path) -> DumpFiles:
        """Dumpy uložené pod jmény, pod kterými je e-Sbírka zveřejňuje."""
        return cls(
            versions=directory / VERSIONS_DUMP,
            nodes=directory / NODES_DUMP,
            texts=directory / TEXTS_DUMP,
        )

    def require_present(self) -> None:
        """Ověří, že jsou všechny dumpy na místě, dřív než se cokoli smaže."""
        missing = [path for path in (self.versions, self.nodes, self.texts) if not path.exists()]
        if missing:
            raise MissingDumpError(f"Chybí dump: {', '.join(str(path) for path in missing)}")


@dataclass(frozen=True)
class ImportSummary:
    """Kolik vybraných znění, jejich uzlů a textů úložiště převzalo."""

    versions: int
    nodes: int
    texts: int


class FragmentImport(Protocol):
    """Co potřebuje ten, kdo plní úložiště fragmentů z dumpů."""

    def reset(self) -> None: ...

    def add_published(self, records: Iterable[VersionRecord]) -> None: ...

    def add_versions(self, records: Iterable[VersionRecord]) -> None: ...

    def add_nodes(self, nodes: Iterable[DumpNode]) -> int: ...

    def add_texts(self, texts: Iterable[DumpText]) -> int: ...


def import_dumps(store: FragmentImport, dumps: DumpFiles, day: date) -> ImportSummary:
    """Naplní úložiště znovu: vyhlášená znění, z nich znění v rozsahu k danému dni,
    jejich uzly a texty."""
    dumps.require_present()
    with open_dump(dumps.versions) as stream:
        records = [version_record_from_item(item) for item in iter_dump_items(stream)]
    selected = select_versions(records, day)
    store.reset()
    store.add_published(published_versions(records))
    store.add_versions(selected)
    with open_dump(dumps.nodes) as stream:
        nodes = store.add_nodes(node_from_item(item) for item in iter_dump_items(stream))
    with open_dump(dumps.texts) as stream:
        texts = store.add_texts(text_from_item(item) for item in iter_dump_items(stream))
    return ImportSummary(versions=len(selected), nodes=nodes, texts=texts)


class CorrectionSource(Protocol):
    def for_act(self, act: str) -> list[Correction]: ...


@dataclass(frozen=True)
class ChunkSettings:
    """Jak se ze znění skládají chunky, stejné pro všechna znění."""

    max_chars: int
    corrections: CorrectionSource
    retrieved_on: date


# Jméno, které souboru chunků dává `chunk_file_name`: sbírka_rok_číslo_znění.json
CHUNK_FILE_NAME = re.compile(r"[a-z0-9]+_\d{4}_[^_]+_\d{4}-\d{2}-\d{2}\.json")


class UnusableVersionError(ValueError):
    """Ze znění nevzniknou chunky: nemá text, nemá jednotky, nebo mají jednotky stejné ID."""


@dataclass(frozen=True)
class SkippedVersion:
    """Znění, ze kterého soubor chunků nevznikl, a proč."""

    version: Version
    reason: str


@dataclass(frozen=True)
class ChunkSummary:
    """Zapsané soubory chunků a přeskočená znění."""

    written: list[Path]
    chunks: int
    skipped: list[SkippedVersion]
    corrections: list[Outcome]  # jak dopadly opravy dat v zapsaných zněních
    removed: list[Path]  # soubory znění, která v úložišti už nejsou


class FragmentSource(Protocol):
    """Co potřebuje ten, kdo skládá chunky vybraných znění."""

    def versions(self) -> list[SelectedVersion]: ...

    def fragments(self, version: Version) -> list[Fragment]: ...


def chunk_versions(source: FragmentSource, output: Path, settings: ChunkSettings) -> ChunkSummary:
    """Zapíše do adresáře `output` soubor chunků každého vybraného znění.

    Znění, ze kterého chunky nevzniknou, přeskočí a v souhrnu řekne proč;
    jedno vadné znění nezastaví naplnění celé Sbírky. Soubory chunků znění,
    která v úložišti nejsou, z adresáře smaže.
    """
    output.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    chunk_count = 0
    skipped: list[SkippedVersion] = []
    outcomes: list[Outcome] = []
    chunker = _VersionChunker(source, settings.max_chars)
    for selected in source.versions():
        corrections = settings.corrections.for_act(selected.act)
        try:
            chunks = chunker.chunks(selected, corrections)
        except UnusableVersionError as error:
            skipped.append(SkippedVersion(selected.version, str(error)))
            continue
        outcomes.extend(review_corrections(corrections, chunks))
        path = output / chunk_file_name(selected.version)
        act = describe_act(selected.act, selected.citation, selected.title)
        write_chunk_file(
            path, chunk_file(act, selected.version, chunks, retrieved_on=settings.retrieved_on)
        )
        written.append(path)
        chunk_count += len(chunks)
    return ChunkSummary(
        written=written,
        chunks=chunk_count,
        skipped=skipped,
        corrections=outcomes,
        removed=_remove_stale_chunk_files(output, kept=set(written)),
    )


def _remove_stale_chunk_files(output: Path, kept: set[Path]) -> list[Path]:
    """Smaže soubory chunků, které tento běh nezapsal.

    Adresář pak nese právě znění v rozsahu, takže indexer nedostane znění,
    které z rozsahu vypadlo, se zastaralou platností. Jiné soubory zůstávají.
    """
    stale = sorted(
        path
        for path in output.iterdir()
        if CHUNK_FILE_NAME.fullmatch(path.name) and path not in kept
    )
    for path in stale:
        path.unlink()
    return stale


class _VersionChunker:
    """Skládá chunky jednoho vybraného znění za druhým."""

    def __init__(self, source: FragmentSource, max_chars: int) -> None:
        self._source = source
        self._max_chars = max_chars

    def chunks(
        self, selected: SelectedVersion, corrections: list[Correction]
    ) -> list[EsbirkaChunk]:
        try:
            fragments = self._source.fragments(selected.version)
            chunks = build_chunks(
                fragments,
                selected.version,
                act=selected.act,
                source=version_source(selected.act, selected.version),
                max_chars=self._max_chars,
                corrections=corrections,
            )
        except (EmptyVersionError, DuplicateChunkIdError) as error:
            raise UnusableVersionError(str(error)) from error
        if not chunks:
            raise UnusableVersionError(f"Z {len(fragments)} fragmentů znění nevznikl žádný chunk.")
        return chunks


def version_catalog(published: Iterable[Version]) -> VersionCatalog:
    """Katalog vyhlášených znění pro indexer: identifikátor znění a jeho platnost."""
    return VersionCatalog(
        source_system=SOURCE_SYSTEM,
        versions={
            eli_id(version.iri): Validity(valid_from=version.valid_from, valid_to=version.valid_to)
            for version in published
        },
    )


def chunk_file_name(version: Version) -> str:
    """Znění 'cz/sb/2012/89/2026-01-01' → 'sb_2012_89_2026-01-01.json'.

    Jméno vychází z identifikátoru znění, ne z účinnosti: vyhlášené znění
    má účinnost od data vyhlášení, ale v identifikátoru nuly.
    """
    version_id = eli_id(version.iri).removeprefix(f"{JURISDICTION}/")
    return f"{version_id.replace('/', '_')}.json"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DEFAULT_STORE = Path("esbirka/fragments.sqlite")
DEFAULT_OUTPUT = Path("esbirka/chunks")
DEFAULT_CATALOG = Path("esbirka/catalog.json")
DEFAULT_ACTS = Path("esbirka/acts.json")


def main(argv: Sequence[str] | None = None, today: date | None = None) -> None:
    today = today or date.today()
    args = _parser(today).parse_args(argv)
    if args.command == "acts":
        _run_acts(args)
    elif args.command == "import":
        _run_import(SqliteFragmentStore(args.store), args)
    else:
        _run_chunk(SqliteFragmentStore(args.store), args, today)


def _parser(today: date) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Prvotní naplnění z hromadných dumpů e-Sbírky.")
    commands = ap.add_subparsers(dest="command", required=True)
    importing = commands.add_parser(
        "import", help="Načti znění v rozsahu, jejich uzly a texty z dumpů 001, 003 a 004."
    )
    importing.add_argument(
        "dumps", type=Path, help=f"Adresář se staženými {VERSIONS_DUMP}, {NODES_DUMP}, {TEXTS_DUMP}"
    )
    importing.add_argument(
        "--date",
        type=date.fromisoformat,
        default=today,
        help="Den, ke kterému se určuje rozsah (výchozí: dnes)",
    )
    _add_store_argument(importing, help_suffix="; jeho obsah se nahradí")
    chunking = commands.add_parser(
        "chunk", help="Zapiš soubor chunků (formát 2) každého znění v úložišti."
    )
    _add_store_argument(chunking)
    chunking.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Adresář souborů chunků (výchozí: {DEFAULT_OUTPUT})",
    )
    chunking.add_argument(
        "--catalog",
        type=Path,
        default=DEFAULT_CATALOG,
        help=(
            f"Katalog všech vyhlášených znění pro indexer.py --catalog (výchozí: {DEFAULT_CATALOG})"
        ),
    )
    chunking.add_argument(
        "--max-chars",
        type=int,
        default=MAX_CHUNK_CHARS,
        help=f"Delší jednotky rozděl na části po odstavcích (výchozí: {MAX_CHUNK_CHARS} znaků)",
    )
    chunking.add_argument(
        "--corrections",
        type=Path,
        default=DEFAULT_CORRECTIONS_DIR,
        help="Adresář se soubory oprav dat <akt>.toml (výchozí: corrections/ v repozitáři)",
    )
    acts = commands.add_parser(
        "acts",
        help=f"Zapiš katalog všech aktů a jejich novel z dumpů {ACTS_DUMP} a {AMENDMENT_LINKS_DUMP}.",
    )
    acts.add_argument("dumps", type=Path, help="Adresář se staženými dumpy")
    acts.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_ACTS,
        help=f"Katalog aktů pro indexer.py --acts (výchozí: {DEFAULT_ACTS})",
    )
    return ap


def _add_store_argument(parser: argparse.ArgumentParser, help_suffix: str = "") -> None:
    parser.add_argument(
        "--store",
        type=Path,
        default=DEFAULT_STORE,
        help=f"Úložiště fragmentů{help_suffix} (výchozí: {DEFAULT_STORE})",
    )


def _run_acts(args: argparse.Namespace) -> None:
    missing = [
        name for name in (ACTS_DUMP, AMENDMENT_LINKS_DUMP) if not (args.dumps / name).is_file()
    ]
    if missing:
        _fail(f"V {args.dumps} chybí {', '.join(missing)}.")
    catalog = act_catalog_from_dumps(args.dumps)
    write_act_catalog(args.output, catalog)
    print(f"Akty: {len(catalog.acts)}, novely: {len(catalog.amendments)}")
    print(f"Katalog aktů: {args.output}")


def _run_import(store: SqliteFragmentStore, args: argparse.Namespace) -> None:
    try:
        summary = import_dumps(store, DumpFiles.in_directory(args.dumps), args.date)
    except MissingDumpError as error:
        _fail(str(error))
    print(f"Vybraná znění: {summary.versions}, uzly: {summary.nodes}, texty: {summary.texts}")


def _run_chunk(store: SqliteFragmentStore, args: argparse.Namespace, today: date) -> None:
    settings = ChunkSettings(
        max_chars=args.max_chars,
        corrections=TomlCorrections(args.corrections),
        retrieved_on=today,
    )
    try:
        # Katalog se čte první: úložiště bez vyhlášených znění se odmítne dřív, než se cokoli zapíše.
        catalog = version_catalog(store.published())
        summary = chunk_versions(store, args.output, settings)
    except MissingStoreError as error:
        _fail(f"{error} Spusť nejdřív krok import.")
    except CorrectionError as error:
        _fail(str(error))
    print(f"Zapsané soubory chunků: {len(summary.written)} ({args.output})")
    print(f"Chunky: {summary.chunks}")
    report_corrections(summary.corrections)
    print(f"Přeskočená znění: {len(summary.skipped)}")
    for skipped in summary.skipped:
        print(f"Přeskočeno {eli_id(skipped.version.iri)}: {skipped.reason}", file=sys.stderr)
    print(f"Smazané soubory znění mimo rozsah: {len(summary.removed)}")
    for removed in summary.removed:
        print(f"Smazáno {removed.name}")
    write_catalog(args.catalog, catalog)
    print(f"Katalog vyhlášených znění: {len(catalog.versions)} ({args.catalog})")


def _fail(message: str) -> NoReturn:
    print(f"Chyba: {message}", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
