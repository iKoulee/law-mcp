"""Testy tabulky chunků nad skutečnou LanceDB v `tmp_path`."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import lancedb
import pytest

from chunk_table import LOOKUP_BATCH_SIZE, ChunkTable, RowFingerprint, sql_string
from conftest import FAKE_DIMENSIONS, chunk_row, fake_vector
from indexer import TABLE_NAME, make_schema

VERSION = "cz/sb/2012/89/2026-01-01"
# Apostrof v identifikátoru nesmí rozbít filtr tabulky.
ODD_VERSION = "cz/sb/2012/89/l'znění"


@pytest.fixture
def lance_table(tmp_path: Path) -> Any:
    database = lancedb.connect(str(tmp_path / "db"))
    return database.create_table(TABLE_NAME, schema=make_schema(FAKE_DIMENSIONS))


@pytest.fixture
def table(lance_table: Any) -> ChunkTable:
    return ChunkTable(lance_table)


def ids_of(lance_table: Any) -> list[str]:
    return sorted(stored["id"] for stored in lance_table.to_arrow().to_pylist())


def table_versions(lance_table: Any) -> list[int]:
    return sorted(listed["version"] for listed in lance_table.list_versions())


def write_versions(table: ChunkTable, count: int, first: int = 0) -> None:
    """Zapíše `count` znění, každé zvlášť, jako indexer: každý zápis je nová verze tabulky."""
    for number in range(first, first + count):
        version_id = f"{VERSION}/{number}"
        table.replace_version(version_id, [chunk_row(str(number), version_id)])


def test_fingerprints_group_the_rows_by_version(table: ChunkTable) -> None:
    first = chunk_row("a", text="první")
    odd = chunk_row("b", ODD_VERSION, ordinal=7)
    table.replace_version(VERSION, [first])
    table.replace_version(ODD_VERSION, [odd])

    assert table.fingerprints() == {
        VERSION: {"a": RowFingerprint.of(first)},
        ODD_VERSION: {"b": RowFingerprint.of(odd)},
    }


def test_fingerprint_of_a_row_leaves_out_the_vector_and_the_texts() -> None:
    fingerprint = RowFingerprint.of(chunk_row("a", text="první", source="e-Sbírka"))

    assert (fingerprint.content_hash, fingerprint.source) == ("otisk první", "e-Sbírka")
    assert not {"vector", "embed_text", "text", "breadcrumb"} & set(vars(fingerprint))


def test_fingerprints_of_an_empty_table_are_empty(table: ChunkTable) -> None:
    assert table.fingerprints() == {}


def test_replace_version_drops_the_rows_the_version_no_longer_has(
    table: ChunkTable, lance_table: Any
) -> None:
    table.replace_version(VERSION, [chunk_row("a"), chunk_row("b")])
    table.replace_version(ODD_VERSION, [chunk_row("c", ODD_VERSION)])

    table.replace_version(VERSION, [chunk_row("b")])

    assert ids_of(lance_table) == ["b", "c"]


def test_vectors_finds_stored_vectors_by_content_hash_across_lookup_batches(
    table: ChunkTable,
) -> None:
    texts = [f"text {number}" for number in range(LOOKUP_BATCH_SIZE + 1)]
    table.replace_version(VERSION, [chunk_row(text, text=text) for text in texts])

    vectors = table.vectors([f"otisk {text}" for text in texts] + ["neznámý otisk"])

    assert len(vectors) == len(texts)
    assert vectors["otisk text 0"] == pytest.approx(fake_vector("text 0"))


def test_set_validity_changes_only_the_rows_of_the_version(
    table: ChunkTable, lance_table: Any
) -> None:
    table.replace_version(ODD_VERSION, [chunk_row("a", ODD_VERSION)])
    table.replace_version(VERSION, [chunk_row("b")])

    table.set_validity(ODD_VERSION, "2026-01-01", "2026-06-30")

    validity = {stored["id"]: stored["valid_to"] for stored in lance_table.to_arrow().to_pylist()}
    assert validity == {"a": "2026-06-30", "b": None}


def test_remove_version_drops_all_its_rows(table: ChunkTable, lance_table: Any) -> None:
    table.replace_version(ODD_VERSION, [chunk_row("a", ODD_VERSION), chunk_row("b", ODD_VERSION)])
    table.replace_version(VERSION, [chunk_row("c")])

    table.remove_version(ODD_VERSION)

    assert ids_of(lance_table) == ["c"]


def test_sql_string_doubles_an_apostrophe() -> None:
    assert sql_string("l'znění") == "'l''znění'"


def test_compact_merges_the_fragments_of_many_small_writes(
    table: ChunkTable, lance_table: Any
) -> None:
    for number in range(3):
        table.replace_version(
            f"{VERSION}/{number}", [chunk_row(str(number), f"{VERSION}/{number}")]
        )

    table.compact()

    assert lance_table.stats()["fragment_stats"]["num_fragments"] == 1
    assert ids_of(lance_table) == ["0", "1", "2"]


class OptimizeRecorder:
    """Tabulka LanceDB, která jen zaznamená, s jakými argumenty ji kdo optimalizoval."""

    def __init__(self) -> None:
        self.cleanups: list[timedelta | None] = []

    def optimize(self, *, cleanup_older_than: timedelta | None = None) -> None:
        self.cleanups.append(cleanup_older_than)


def test_compact_removes_no_version_a_running_query_may_read() -> None:
    # Verzi starou měsíc, kterou první zápis běhu právě vystřídal, by výchozí úklid
    # LanceDB (verze starší sedmi dní) smazal i pod rozběhnutým dotazem.
    recorder = OptimizeRecorder()

    ChunkTable(recorder).compact()

    [cleanup_older_than] = recorder.cleanups
    assert cleanup_older_than is not None
    assert cleanup_older_than > timedelta(days=365 * 10)


def test_remove_versions_superseded_before_keeps_only_the_latest_one(
    table: ChunkTable, lance_table: Any
) -> None:
    write_versions(table, 3)
    table.compact()

    table.remove_versions_superseded_before(datetime.now())

    assert table_versions(lance_table) == [lance_table.version]
    assert ids_of(lance_table) == ["0", "1", "2"]


def test_remove_versions_superseded_before_leaves_a_running_query_its_version(
    table: ChunkTable, lance_table: Any, tmp_path: Path
) -> None:
    write_versions(table, 2)
    moment = datetime.now()
    running_query = lancedb.connect(str(tmp_path / "db")).open_table(TABLE_NAME)
    running_query.checkout(lance_table.version)
    write_versions(table, 2, first=2)
    table.compact()

    table.remove_versions_superseded_before(moment)

    assert running_query.count_rows() == 2
    assert ids_of(running_query) == ["0", "1"]


# ---------------------------------------------------------------------------
# Čtení pro server
# ---------------------------------------------------------------------------


def test_unit_rows_give_every_part_of_the_unit_in_document_order(table: ChunkTable) -> None:
    second = chunk_row("a#2", number="5", label="§ 5", part=2, part_count=2, ordinal=6)
    first = chunk_row("a#1", number="5", label="§ 5", part=1, part_count=2, ordinal=5)
    table.replace_version(VERSION, [second, chunk_row("b", number="6", ordinal=7), first])

    rows = table.unit_rows(VERSION, "paragraf", "5")

    assert [stored["id"] for stored in rows] == ["a#1", "a#2"]


def test_unit_rows_leave_out_the_vector(table: ChunkTable) -> None:
    table.replace_version(VERSION, [chunk_row("a")])

    assert "vector" not in table.unit_rows(VERSION, "paragraf", "1")[0]


def test_unit_rows_of_another_version_are_not_given(table: ChunkTable) -> None:
    table.replace_version(ODD_VERSION, [chunk_row("a", ODD_VERSION)])

    assert table.unit_rows(VERSION, "paragraf", "1") == []
    assert len(table.unit_rows(ODD_VERSION, "paragraf", "1")) == 1


def test_version_parts_give_the_unit_part_and_content_hash_in_document_order(
    table: ChunkTable,
) -> None:
    second = chunk_row("b", label="§ 2", number="2", ordinal=2, text="b")
    table.replace_version(VERSION, [second, chunk_row("a", ordinal=1, text="a")])

    assert table.version_parts(VERSION) == [
        {"label": "§ 1", "unit": "paragraf", "number": "1", "part": 1, "content_hash": "otisk a"},
        {"label": "§ 2", "unit": "paragraf", "number": "2", "part": 1, "content_hash": "otisk b"},
    ]


def test_table_without_a_vector_index_has_no_vector_index_type(table: ChunkTable) -> None:
    table.build_fulltext_index()

    assert table.vector_index_type() is None


def test_vector_index_type_names_the_ann_index_of_the_vectors(
    table: ChunkTable, lance_table: Any
) -> None:
    lance_table.add([chunk_row(str(number), text=str(number)) for number in range(300)])
    lance_table.create_index(metric="cosine", num_partitions=2, num_sub_vectors=2)

    assert table.vector_index_type() == "IvfPq"


def test_vector_index_quantizes_the_vectors_by_scalars(table: ChunkTable, lance_table: Any) -> None:
    lance_table.add([chunk_row(str(number), text=str(number)) for number in range(300)])

    table.build_vector_index()

    assert table.vector_index_type() == "IvfSq"
