"""Soubor chunků jednoho znění: popis aktu, popis znění a chunky.

Formát 2 je JSON objekt `{"format_version": 2, "act": {…}, "version": {…},
"chunks": […]}`. Starší výstupy chunkerů (holý seznam chunků) akt ani znění
nenesou, a proto se odmítají.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from law_model import Act, ActVersion

FORMAT_VERSION = 2

type ChunkRecord = dict[str, Any]


class ChunkFileError(ValueError):
    """Soubor chunků nemá očekávaný formát."""


@dataclass(frozen=True)
class ChunkFile:
    """Chunky jednoho znění spolu s tím, kterému aktu a znění patří."""

    act: Act
    version: ActVersion
    chunks: list[ChunkRecord]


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
            "Indexovat jdou jen soubory z chunker_esbirka.py."
        )
    if document.get("format_version") != FORMAT_VERSION:
        raise ChunkFileError(
            f"{path.name} má verzi formátu {document.get('format_version')}, "
            f"podporovaná je {FORMAT_VERSION}."
        )
    try:
        return ChunkFile(
            act=Act(**document["act"]),
            version=ActVersion(**document["version"]),
            chunks=document["chunks"],
        )
    except (KeyError, TypeError) as error:
        raise ChunkFileError(f"V {path.name} chybí popis aktu nebo znění: {error}") from error
