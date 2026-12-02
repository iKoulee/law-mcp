"""
Prvotní naplnění z hromadných dumpů e-Sbírky.

Krok `import` vybere z dumpu 001 znění v rozsahu (`esbirka_scope`) a do
úložiště fragmentů uloží jejich uzly z dumpu 003 a texty z dumpu 004.
Krok `chunk` složí z každého uloženého znění soubor chunků ve formátu 2,
stejný, jaký píše `chunker_esbirka.py` ze SPARQL endpointu; indexuje se
pak `indexer.py`.

Použití:
  uv run python src/esbirka_load.py import DUMPS --store esbirka/fragments.sqlite
  uv run python src/esbirka_load.py chunk --store esbirka/fragments.sqlite --output esbirka/chunks
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol

from chunk_file import write_chunk_file
from chunker_esbirka import DuplicateChunkIdError, build_chunks, chunk_file, version_source
from esbirka_corrections import Correction, Outcome, review_corrections
from esbirka_dump import iter_dump_items, open_dump
from esbirka_fragment_dump import DumpNode, DumpText, node_from_item, text_from_item
from esbirka_fragment_store import SelectedVersion
from esbirka_fragments import EmptyVersionError
from esbirka_model import JURISDICTION, EsbirkaChunk, Fragment, Version, describe_act, eli_id
from esbirka_scope import select_versions
from esbirka_version_dump import VersionRecord, version_record_from_item

VERSIONS_DUMP = "001PravniAktZneni.json.gz"
NODES_DUMP = "003PravniAktZneniFragment.json.gz"
TEXTS_DUMP = "004PravniAktFragment.json.gz"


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


@dataclass(frozen=True)
class ImportSummary:
    """Kolik vybraných znění, jejich uzlů a textů úložiště převzalo."""

    versions: int
    nodes: int
    texts: int


class FragmentImport(Protocol):
    """Co potřebuje ten, kdo plní úložiště fragmentů z dumpů."""

    def reset(self) -> None: ...

    def add_versions(self, records: Iterable[VersionRecord]) -> None: ...

    def add_nodes(self, nodes: Iterable[DumpNode]) -> int: ...

    def add_texts(self, texts: Iterable[DumpText]) -> int: ...


def import_dumps(store: FragmentImport, dumps: DumpFiles, day: date) -> ImportSummary:
    """Naplní úložiště znovu: znění v rozsahu k danému dni, jejich uzly a texty."""
    with open_dump(dumps.versions) as stream:
        records = [version_record_from_item(item) for item in iter_dump_items(stream)]
    selected = select_versions(records, day)
    store.reset()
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
    skipped: list[SkippedVersion]
    corrections: list[Outcome]  # jak dopadly opravy dat v zapsaných zněních


class FragmentSource(Protocol):
    """Co potřebuje ten, kdo skládá chunky vybraných znění."""

    def versions(self) -> list[SelectedVersion]: ...

    def fragments(self, version: Version) -> list[Fragment]: ...


def chunk_versions(source: FragmentSource, output: Path, settings: ChunkSettings) -> ChunkSummary:
    """Zapíše do adresáře `output` soubor chunků každého vybraného znění.

    Znění, ze kterého chunky nevzniknou, přeskočí a v souhrnu řekne proč;
    jedno vadné znění nezastaví naplnění celé Sbírky.
    """
    output.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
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
        act = describe_act(selected.act, selected.citation)
        write_chunk_file(
            path, chunk_file(act, selected.version, chunks, retrieved_on=settings.retrieved_on)
        )
        written.append(path)
    return ChunkSummary(written=written, skipped=skipped, corrections=outcomes)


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


def chunk_file_name(version: Version) -> str:
    """Znění 'cz/sb/2012/89/2026-01-01' → 'sb_2012_89_2026-01-01.json'.

    Jméno vychází z identifikátoru znění, ne z účinnosti: vyhlášené znění
    má účinnost od data vyhlášení, ale v identifikátoru nuly.
    """
    version_id = eli_id(version.iri).removeprefix(f"{JURISDICTION}/")
    return f"{version_id.replace('/', '_')}.json"
