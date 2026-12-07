"""Korpus pro vyhodnocení embedding modelů: neměnná sada souborů chunků.

Korpus je adresář se soubory chunků formátu 2 (jeden na znění) a s popisem
`corpus.toml`:

    version = "v1"
    max_chars = 8000
    skip = ["cz/sb/2012/89:paragraf:3080"]

`max_chars` je limit, se kterým chunker jednotky dělil, `skip` jednotky, které
se nevyhodnocují. Jiné dělení nebo jiná znění jsou nový korpus s novou verzí.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from chunk_file import ChunkFile, ChunkFileError, ChunkRecord, read_chunk_file
from law_model import UnitKind, UnitRef

DESCRIPTION_FILE = "corpus.toml"
_CHUNK_FILE_PATTERN = "*.json"
_DESCRIPTION_FIELDS = frozenset({"version", "max_chars", "skip"})


class CorpusError(ValueError):
    """Adresář korpusu nemá popis, nebo jeho soubory nejdou přečíst."""


@dataclass(frozen=True)
class Document:
    """Chunk, jak ho vidí vyhodnocení: čí je, kterou jednotku nese a co se z něj embeduje."""

    chunk_id: str
    unit: UnitRef
    text: str


@dataclass(frozen=True)
class CorpusFile:
    """Soubor chunků v korpusu; otisk a znění dokládají, nad jakými daty měření proběhlo."""

    name: str
    sha256: str
    version_id: str
    retrieved_on: str
    chunk_count: int


@dataclass(frozen=True)
class Corpus:
    version: str
    max_chars: int
    files: tuple[CorpusFile, ...]
    documents: tuple[Document, ...]
    paths: tuple[Path, ...]  # soubory chunků, jak je dostane indexer
    skipped: frozenset[UnitRef]  # jednotky, které nejsou mezi dokumenty

    def units(self) -> frozenset[UnitRef]:
        return frozenset(document.unit for document in self.documents)

    @property
    def retrieved_on(self) -> date:
        """Den, kdy byl stažen nejnovější soubor; znění korpusu jsou účinná k němu."""
        return max(date.fromisoformat(file.retrieved_on) for file in self.files)


@dataclass(frozen=True)
class _Description:
    version: str
    max_chars: int
    skip: frozenset[UnitRef]


def read_corpus(directory: Path) -> Corpus:
    description = _read_description(directory / DESCRIPTION_FILE)
    files: list[CorpusFile] = []
    documents: list[Document] = []
    paths = sorted(directory.glob(_CHUNK_FILE_PATTERN))
    for path in paths:
        chunk_file = _read_chunk_file(path)
        files.append(_corpus_file(path, chunk_file))
        documents.extend(
            document for document in _documents(chunk_file) if document.unit not in description.skip
        )
    if not documents:
        raise CorpusError(f"Korpus {directory} neobsahuje žádný chunk.")
    return Corpus(
        version=description.version,
        max_chars=description.max_chars,
        files=tuple(files),
        documents=tuple(documents),
        paths=tuple(paths),
        skipped=description.skip,
    )


def _read_description(path: Path) -> _Description:
    if not path.is_file():
        raise CorpusError(f"V {path.parent} chybí popis korpusu {DESCRIPTION_FILE}.")
    try:
        return _parse_description(path.read_text(encoding="utf-8"))
    except CorpusError as error:
        raise CorpusError(f"{path.name}: {error}") from error


def _parse_description(text: str) -> _Description:
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise CorpusError(f"neplatný TOML: {error}") from error
    unknown = sorted(set(document) - _DESCRIPTION_FIELDS)
    if unknown:
        raise CorpusError(f"neznámé pole: {', '.join(unknown)}")
    version = _required(document, "version")
    max_chars = _required(document, "max_chars")
    if not isinstance(version, str):
        raise CorpusError("pole version musí být text")
    # bool je podtřídou int, limitem znaků ale být nemůže.
    if type(max_chars) is not int:
        raise CorpusError("pole max_chars musí být celé číslo")
    return _Description(
        version=version, max_chars=max_chars, skip=_skipped_units(document.get("skip", []))
    )


def _required(document: Mapping[str, object], key: str) -> object:
    if key not in document:
        raise CorpusError(f"chybí pole {key}")
    return document[key]


def _skipped_units(value: object) -> frozenset[UnitRef]:
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise CorpusError("pole skip musí být seznam textů AKT:JEDNOTKA:ČÍSLO")
    try:
        return frozenset(UnitRef.parse(entry) for entry in value)
    except ValueError as error:
        raise CorpusError(str(error)) from error


def _read_chunk_file(path: Path) -> ChunkFile:
    try:
        return read_chunk_file(path)
    except ChunkFileError as error:
        raise CorpusError(str(error)) from error


def _corpus_file(path: Path, chunk_file: ChunkFile) -> CorpusFile:
    return CorpusFile(
        name=path.name,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        version_id=chunk_file.version.version_id,
        retrieved_on=chunk_file.version.retrieved_on,
        chunk_count=len(chunk_file.chunks),
    )


def _documents(chunk_file: ChunkFile) -> list[Document]:
    return [_document(chunk, chunk_file.act.act_id) for chunk in chunk_file.chunks]


def _document(chunk: ChunkRecord, act_id: str) -> Document:
    return Document(
        chunk_id=chunk["id"],
        unit=UnitRef(act_id=act_id, unit=UnitKind(chunk["unit"]), number=chunk["number"]),
        text=chunk["embed_text"],
    )
