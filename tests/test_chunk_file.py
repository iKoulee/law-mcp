"""Testy formátu souboru chunků: akt, znění a chunky jednoho znění."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chunk_file import FORMAT_VERSION, ChunkFile, ChunkFileError, read_chunk_file, write_chunk_file
from conftest import CHUNK_FIXTURES, OZ_ACT, OZ_ACT_VERSION

CHUNKS = [{"id": "cz/sb/2012/89/2026-01-01/dokument/norma/par_1", "number": "1", "text": "Text."}]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "chunks.json"


def test_written_file_reads_back_with_act_version_and_chunks(path: Path) -> None:
    chunk_file = ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=CHUNKS)

    write_chunk_file(path, chunk_file)

    assert read_chunk_file(path) == chunk_file


def test_written_file_records_the_format_version(path: Path) -> None:
    write_chunk_file(path, ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=CHUNKS))

    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == FORMAT_VERSION == 2


def test_written_file_keeps_czech_characters_readable(path: Path) -> None:
    chunks = [{"id": "x", "text": "Příliš žluťoučký kůň"}]

    write_chunk_file(path, ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=chunks))

    assert "Příliš žluťoučký kůň" in path.read_text(encoding="utf-8")


def test_reading_a_bare_list_of_chunks_raises() -> None:
    legacy = CHUNK_FIXTURES / "oz_docx_excerpt.json"

    with pytest.raises(ChunkFileError, match=r"oz_docx_excerpt\.json je ve starém formátu"):
        read_chunk_file(legacy)


def test_reading_an_unknown_format_version_raises(path: Path) -> None:
    path.write_text(json.dumps({"format_version": 3, "chunks": []}), encoding="utf-8")

    with pytest.raises(ChunkFileError, match="verzi formátu 3"):
        read_chunk_file(path)


def test_reading_a_file_without_act_description_raises(path: Path) -> None:
    path.write_text(json.dumps({"format_version": 2, "chunks": []}), encoding="utf-8")

    with pytest.raises(ChunkFileError, match="chybí popis aktu nebo znění"):
        read_chunk_file(path)
