"""
Prvotní naplnění z hromadných dumpů e-Sbírky.

Krok `import` vybere z dumpu 001 znění v rozsahu (`esbirka_scope`) a do
úložiště fragmentů uloží jejich uzly z dumpu 003, texty z dumpu 004 a odkazy
jejich jednotek z dumpu 008. Krok `chunk` složí z každého uloženého znění
soubor chunků ve formátu 4, stejný, jaký píše `chunker_esbirka.py` ze SPARQL
endpointu, a k tomu odkazy znění; indexuje se pak `indexer.py`. Krok `acts` zapíše z dumpů 002 a 007 katalog všech aktů
a jejich novel a z dumpu 001 dny jejich zrušení; indexer ho přenese do
metadat (`--acts`).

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
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import NoReturn, Protocol

from act_catalog import write_act_catalog
from chunk import DuplicateChunkIdError
from chunk_file import remove_stale_chunk_files, write_chunk_file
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
from esbirka_reference_dump import REFERENCES_DUMP, DumpReference, references_from_item
from esbirka_scope import (
    DEFAULT_HISTORY_FROM,
    History,
    VersionScope,
    end_at_repeal,
    published_versions,
)
from esbirka_version_dump import VERSIONS_DUMP, VersionRecord, version_record_from_item
from law_model import Reference
from unit_splitting import MAX_CHUNK_CHARS
from version_catalog import Validity, VersionCatalog, write_catalog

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
    references: Path  # 008: odkazy jednotek

    @classmethod
    def in_directory(cls, directory: Path) -> DumpFiles:
        """Dumpy uložené pod jmény, pod kterými je e-Sbírka zveřejňuje."""
        return cls(
            versions=directory / VERSIONS_DUMP,
            nodes=directory / NODES_DUMP,
            texts=directory / TEXTS_DUMP,
            references=directory / REFERENCES_DUMP,
        )

    def require_present(self) -> None:
        """Ověří, že jsou všechny dumpy na místě, dřív než se cokoli smaže."""
        paths = (self.versions, self.nodes, self.texts, self.references)
        missing = [path for path in paths if not path.exists()]
        if missing:
            raise MissingDumpError(f"Chybí dump: {', '.join(str(path) for path in missing)}")


@dataclass(frozen=True)
class ImportSummary:
    """Kolik vybraných znění, jejich uzlů, textů a odkazů úložiště převzalo."""

    versions: int
    nodes: int
    texts: int
    references: int


class FragmentImport(Protocol):
    """Co potřebuje ten, kdo plní úložiště fragmentů z dumpů."""

    def reset(self) -> None: ...

    def add_published(self, records: Iterable[VersionRecord]) -> None: ...

    def add_versions(self, records: Iterable[VersionRecord]) -> None: ...

    def add_nodes(self, nodes: Iterable[DumpNode]) -> int: ...

    def add_texts(self, texts: Iterable[DumpText]) -> int: ...

    def add_references(self, references: Iterable[DumpReference]) -> int: ...


def import_dumps(store: FragmentImport, dumps: DumpFiles, scope: VersionScope) -> ImportSummary:
    """Naplní úložiště znovu: vyhlášená znění, z nich znění v rozsahu, jejich uzly,
    texty a odkazy."""
    dumps.require_present()
    with open_dump(dumps.versions) as stream:
        published = published_versions(
            version_record_from_item(item) for item in iter_dump_items(stream)
        )
    # Platnost končí zrušením i u vyhlášených znění, ve výběru i v katalogu znění.
    records = end_at_repeal(published)
    selected = scope.select(records)
    store.reset()
    store.add_published(records)
    store.add_versions(selected)
    with open_dump(dumps.nodes) as stream:
        nodes = store.add_nodes(node_from_item(item) for item in iter_dump_items(stream))
    with open_dump(dumps.texts) as stream:
        texts = store.add_texts(text_from_item(item) for item in iter_dump_items(stream))
    with open_dump(dumps.references) as stream:
        references = store.add_references(
            found for item in iter_dump_items(stream) for found in references_from_item(item)
        )
    return ImportSummary(versions=len(selected), nodes=nodes, texts=texts, references=references)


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

    def references(self, version: Version) -> list[Reference]: ...


def chunk_versions(source: FragmentSource, output: Path, settings: ChunkSettings) -> ChunkSummary:
    """Zapíše do adresáře `output` soubor chunků každého vybraného znění.

    Znění, ze kterého chunky nevzniknou, přeskočí a v souhrnu řekne proč;
    jedno vadné znění nezastaví naplnění celé Sbírky. Soubory chunků znění,
    která v úložišti nejsou, z adresáře smaže.
    """
    # Znění se čtou první: starší úložiště se odmítne dřív, než vznikne výstupní adresář.
    selected_versions = source.versions()
    output.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    chunk_count = 0
    skipped: list[SkippedVersion] = []
    outcomes: list[Outcome] = []
    chunker = _VersionChunker(source, settings.max_chars)
    for selected in selected_versions:
        corrections = settings.corrections.for_act(selected.act)
        try:
            chunks = chunker.chunks(selected, corrections)
        except UnusableVersionError as error:
            skipped.append(SkippedVersion(selected.version, str(error)))
            continue
        outcomes.extend(review_corrections(corrections, chunks))
        path = output / chunk_file_name(selected.version)
        act = describe_act(selected.act, selected.citation, selected.title)
        version_file = chunk_file(act, selected.version, chunks, retrieved_on=settings.retrieved_on)
        references = tuple(source.references(selected.version))
        write_chunk_file(path, replace(version_file, references=references))
        written.append(path)
        chunk_count += len(chunks)
    return ChunkSummary(
        written=written,
        chunks=chunk_count,
        skipped=skipped,
        corrections=outcomes,
        removed=remove_stale_chunk_files(output, CHUNK_FILE_NAME, kept=set(written)),
    )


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
        "import",
        help="Načti znění v rozsahu, jejich uzly, texty a odkazy z dumpů 001, 003, 004 a 008.",
    )
    importing.add_argument(
        "dumps",
        type=Path,
        help=f"Adresář se staženými {VERSIONS_DUMP}, {NODES_DUMP}, {TEXTS_DUMP}, {REFERENCES_DUMP}",
    )
    importing.add_argument(
        "--date",
        type=date.fromisoformat,
        default=today,
        help="Den, ke kterému se určuje rozsah (výchozí: dnes)",
    )
    history = importing.add_mutually_exclusive_group()
    history.add_argument(
        "--history-from",
        type=date.fromisoformat,
        default=DEFAULT_HISTORY_FROM,
        help="Vyber i minulá znění, která byla účinná v některý den od tohoto "
        f"(výchozí: {DEFAULT_HISTORY_FROM.isoformat()})",
    )
    history.add_argument(
        "--no-history",
        dest="history_from",
        action="store_const",
        const=None,
        help="Vyber jen znění účinná ke dni rozsahu a budoucí",
    )
    importing.add_argument(
        "--repealed-acts",
        action="store_true",
        help="Vyber do historie i znění aktů zrušených do dne rozsahu (jen s --history-from)",
    )
    _add_store_argument(importing, help_suffix="; jeho obsah se nahradí")
    chunking = commands.add_parser(
        "chunk", help="Zapiš soubor chunků (formát 4) každého znění v úložišti."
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
        help=(
            f"Zapiš katalog všech aktů, jejich novel a zrušení z dumpů {ACTS_DUMP}, "
            f"{AMENDMENT_LINKS_DUMP} a {VERSIONS_DUMP}."
        ),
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
        name
        for name in (VERSIONS_DUMP, ACTS_DUMP, AMENDMENT_LINKS_DUMP)
        if not (args.dumps / name).is_file()
    ]
    if missing:
        _fail(f"V {args.dumps} chybí {', '.join(missing)}.")
    catalog = act_catalog_from_dumps(args.dumps)
    write_act_catalog(args.output, catalog)
    print(
        f"Akty: {len(catalog.acts)}, novely: {len(catalog.amendments)}, "
        f"změny jednotek: {len(catalog.unit_changes)}, zrušené akty: {len(catalog.repeals)}"
    )
    print(f"Katalog aktů: {args.output}")


def _scope(args: argparse.Namespace) -> VersionScope:
    if args.history_from is None and args.repealed_acts:
        _fail("Zrušené akty se vybírají jen do historie: --repealed-acts nejde s --no-history.")
    if args.history_from is None:
        return VersionScope(args.date)
    return VersionScope(args.date, History(args.history_from, args.repealed_acts))


def _run_import(store: SqliteFragmentStore, args: argparse.Namespace) -> None:
    try:
        summary = import_dumps(store, DumpFiles.in_directory(args.dumps), _scope(args))
    except MissingDumpError as error:
        _fail(str(error))
    print(
        f"Vybraná znění: {summary.versions}, uzly: {summary.nodes}, texty: {summary.texts}, "
        f"odkazy: {summary.references}"
    )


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
