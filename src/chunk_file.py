"""Soubor chunků jednoho znění: popis aktu, popis znění a chunky.

Formát 3 je JSON objekt `{"format_version": 3, "act": {…}, "version": {…},
"chunks": […]}`. Formát 2 se ještě čte (zmrazené korpusy ho mají): akt v něm
nemá název. Starší výstupy chunkerů (holý seznam chunků) akt ani znění
nenesou, a proto se odmítají.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from chunk import Chunk
from law_model import Act, ActVersion

FORMAT_VERSION = 3
# Formát 2 neznal název aktu.
_FORMAT_WITHOUT_TITLE = 2
_READABLE_FORMATS = (_FORMAT_WITHOUT_TITLE, FORMAT_VERSION)

type ChunkRecord = dict[str, Any]


class ChunkFileError(ValueError):
    """Soubor chunků nemá očekávaný formát."""


@dataclass(frozen=True)
class ChunkFile:
    """Chunky jednoho znění spolu s tím, kterému aktu a znění patří."""

    act: Act
    version: ActVersion
    chunks: list[ChunkRecord]


def chunk_records(chunks: Iterable[Chunk]) -> list[ChunkRecord]:
    """Záznamy chunků v souboru; každý nese i svůj embed text."""
    return [asdict(chunk) | {"embed_text": chunk.to_embed_text()} for chunk in chunks]


def remove_stale_chunk_files(
    directory: Path, chunk_file_name: re.Pattern[str], kept: Collection[Path]
) -> list[Path]:
    """Smaže z adresáře soubory chunků (jména podle vzoru), které nejsou mezi `kept`.

    Adresář pak nese právě znění v rozsahu, takže indexer nedostane znění,
    které z rozsahu vypadlo, se zastaralou platností. Jiné soubory zůstávají.
    """
    stale = sorted(
        path
        for path in directory.iterdir()
        if chunk_file_name.fullmatch(path.name) and path not in kept
    )
    for path in stale:
        path.unlink()
    return stale


def write_chunk_file(path: Path, chunk_file: ChunkFile) -> None:
    document = {
        "format_version": FORMAT_VERSION,
        "act": asdict(chunk_file.act),
        "version": asdict(chunk_file.version),
        "chunks": chunk_file.chunks,
    }
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")


def read_chunk_file(path: Path) -> ChunkFile:
    document = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(document, list):
        raise ChunkFileError(
            f"{path.name} je ve starém formátu bez popisu aktu a znění. "
            "Indexovat jdou jen soubory chunků z chunker_esbirka.py, esbirka_load.py "
            "a eurlex_load.py."
        )
    format_version = document.get("format_version")
    if format_version not in _READABLE_FORMATS:
        raise ChunkFileError(
            f"{path.name} má verzi formátu {format_version}, "
            f"podporované jsou {', '.join(map(str, _READABLE_FORMATS))}."
        )
    try:
        return ChunkFile(
            act=_act(document["act"], format_version),
            version=ActVersion(**document["version"]),
            chunks=document["chunks"],
        )
    except (KeyError, TypeError) as error:
        raise ChunkFileError(f"V {path.name} chybí popis aktu nebo znění: {error}") from error


def _act(record: dict[str, Any], format_version: int) -> Act:
    if format_version == _FORMAT_WITHOUT_TITLE:
        return Act(**record, title="")
    return Act(**record)
