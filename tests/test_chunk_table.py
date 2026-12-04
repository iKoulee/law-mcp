"""Testy tabulky chunků nad skutečnou LanceDB v `tmp_path`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import lancedb
import pytest

from chunk_table import LOOKUP_BATCH_SIZE, ChunkTable, RowFingerprint, sql_string
from conftest import FAKE_DIMENSIONS, fake_vector
from indexer import TABLE_NAME, make_schema

VERSION = "cz/sb/2012/89/2026-01-01"
# Apostrof v identifikátoru nesmí rozbít filtr tabulky.
ODD_VERSION = "cz/sb/2012/89/l'znění"


def row(
    chunk_id: str, version_id: str = VERSION, text: str = "text", **fields: Any
) -> dict[str, Any]:
    base = {
        "vector": fake_vector(text),
        "embed_text": text,
        "id": chunk_id,
        "act_id": "cz/sb/2012/89",
        "version_id": version_id,
        "act_citation": "89/2012 Sb.",
        "unit": "paragraf",
        "number": "1",
        "label": "§ 1",
        "part": 1,
        "part_count": 1,
        "ordinal": 1,
        "heading": "",
        "group_heading": "",
        "breadcrumb": "",
        "text": text,
        "footnotes": [],
        "eli": "",
        "valid_from": "2026-01-01",
        "valid_to": None,
        "content_hash": f"otisk {text}",
        "source": "test",
        "char_count": len(text),
    }
    return base | fields


@pytest.fixture
def lance_table(tmp_path: Path) -> Any:
    database = lancedb.connect(str(tmp_path / "db"))
    return database.create_table(TABLE_NAME, schema=make_schema(FAKE_DIMENSIONS))


@pytest.fixture
def table(lance_table: Any) -> ChunkTable:
    return ChunkTable(lance_table)


def ids_of(lance_table: Any) -> list[str]:
    return sorted(stored["id"] for stored in lance_table.to_arrow().to_pylist())


def test_fingerprints_group_the_rows_by_version(table: ChunkTable) -> None:
    first = row("a", text="první")
    odd = row("b", ODD_VERSION, ordinal=7)
    table.replace_version(VERSION, [first])
    table.replace_version(ODD_VERSION, [odd])

    assert table.fingerprints() == {
        VERSION: {"a": RowFingerprint.of(first)},
        ODD_VERSION: {"b": RowFingerprint.of(odd)},
    }


def test_fingerprint_of_a_row_leaves_out_the_vector_and_the_texts() -> None:
    fingerprint = RowFingerprint.of(row("a", text="první", source="e-Sbírka"))

    assert (fingerprint.content_hash, fingerprint.source) == ("otisk první", "e-Sbírka")
    assert not {"vector", "embed_text", "text", "breadcrumb"} & set(vars(fingerprint))


def test_fingerprints_of_an_empty_table_are_empty(table: ChunkTable) -> None:
    assert table.fingerprints() == {}


def test_replace_version_drops_the_rows_the_version_no_longer_has(
    table: ChunkTable, lance_table: Any
) -> None:
    table.replace_version(VERSION, [row("a"), row("b")])
    table.replace_version(ODD_VERSION, [row("c", ODD_VERSION)])

    table.replace_version(VERSION, [row("b")])

    assert ids_of(lance_table) == ["b", "c"]


def test_vectors_finds_stored_vectors_by_content_hash_across_lookup_batches(
    table: ChunkTable,
) -> None:
    texts = [f"text {number}" for number in range(LOOKUP_BATCH_SIZE + 1)]
    table.replace_version(VERSION, [row(text, text=text) for text in texts])

    vectors = table.vectors([f"otisk {text}" for text in texts] + ["neznámý otisk"])

    assert len(vectors) == len(texts)
    assert vectors["otisk text 0"] == pytest.approx(fake_vector("text 0"))


def test_set_validity_changes_only_the_rows_of_the_version(
    table: ChunkTable, lance_table: Any
) -> None:
    table.replace_version(ODD_VERSION, [row("a", ODD_VERSION)])
    table.replace_version(VERSION, [row("b")])

    table.set_validity(ODD_VERSION, "2026-01-01", "2026-06-30")

    validity = {stored["id"]: stored["valid_to"] for stored in lance_table.to_arrow().to_pylist()}
    assert validity == {"a": "2026-06-30", "b": None}


def test_remove_version_drops_all_its_rows(table: ChunkTable, lance_table: Any) -> None:
    table.replace_version(ODD_VERSION, [row("a", ODD_VERSION), row("b", ODD_VERSION)])
    table.replace_version(VERSION, [row("c")])

    table.remove_version(ODD_VERSION)

    assert ids_of(lance_table) == ["c"]


def test_sql_string_doubles_an_apostrophe() -> None:
    assert sql_string("l'znění") == "'l''znění'"


def test_compact_merges_the_fragments_of_many_small_writes(
    table: ChunkTable, lance_table: Any
) -> None:
    for number in range(3):
        table.replace_version(f"{VERSION}/{number}", [row(str(number), f"{VERSION}/{number}")])

    table.compact()

    assert lance_table.stats()["fragment_stats"]["num_fragments"] == 1
    assert ids_of(lance_table) == ["0", "1", "2"]
