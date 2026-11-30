"""
Charakterizační testy indexeru.

Zachycují chování `indexer.py` tak, jak je, než se začne měnit (datový model,
embedding bez Ollamy, detekce změn). Známé vady jsou v názvu testu označené
`known_defect`. Ollamu nahrazuje `fake_ollama` z conftest.py, LanceDB je
skutečná v `tmp_path`.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import lancedb
import pytest

import chunker_esbirka
import indexer
from chunk_file import ChunkFile, ChunkFileError, write_chunk_file
from conftest import (
    CHUNK_FIXTURES,
    FAKE_DIMENSIONS,
    OZ,
    OZ_ACT,
    OZ_ACT_VERSION,
    TODAY,
    FakeEmbeddings,
    FakeOllama,
    fake_vector,
)
from esbirka_catalog import EsbirkaCatalog
from indexer import (
    MAX_EMBED_CHARS,
    TABLE_NAME,
    IncompatibleDatabaseError,
    dry_run,
    index,
    load_chunks,
)
from law_model import Manifest, UnitKind, UnitRef
from metadata_store import SqliteMetadataStore

OZ_EXCERPT = CHUNK_FIXTURES / "oz_esbirka_excerpt.json"
OLD_FORMAT_EXCERPT = CHUNK_FIXTURES / "oz_docx_excerpt.json"
OZ_NORM = "cz/sb/2012/89/2026-01-01/dokument/norma"
OZ_EXCERPT_IDS = [
    f"{OZ_NORM}/cast_1/hlava_1/dil_1/par_1",
    f"{OZ_NORM}/cast_1/hlava_1/dil_1/par_2",
    f"{OZ_NORM}/cast_4/hlava_2/dil_1/oddil_2/pododdil_1/par_2079",
    f"{OZ_NORM}/cast_5/hlava_2/dil_2/par_3081",
]
OZ_PARAGRAPH_3080 = UnitRef(OZ_ACT.act_id, UnitKind.PARAGRAPH, "3080")
OTHER_ACT_FILE = ChunkFile(
    act=replace(OZ_ACT, act_id="cz/sb/2099/1", source_key="sb/2099/1", citation="1/2099 Sb."),
    version=replace(OZ_ACT_VERSION, act_id="cz/sb/2099/1", version_id="cz/sb/2099/1/2099-01-01"),
    chunks=[],
)
CONNECTION_PROBE = ["test"]
MANIFEST = Manifest(
    schema_version=2, embedding_model="nomic-embed-text", embedding_dimensions=FAKE_DIMENSIONS
)
STORED_COLUMNS = [
    "vector",
    "embed_text",
    "id",
    "act_id",
    "version_id",
    "act_citation",
    "unit",
    "number",
    "label",
    "part",
    "part_count",
    "ordinal",
    "heading",
    "group_heading",
    "breadcrumb",
    "text",
    "footnotes",
    "eli",
    "valid_from",
    "valid_to",
    "content_hash",
    "source",
    "char_count",
]


# ---------------------------------------------------------------------------
# Pomocné konstrukce
# ---------------------------------------------------------------------------


def chunk(number: str, text: str = "Text paragrafu.", **fields: Any) -> dict[str, Any]:
    base = {
        "id": f"test_§_{number}",
        "number": number,
        "heading": "",
        "text": text,
        "breadcrumb": "",
        "source": "test.docx",
        "char_count": len(text),
        "unit": "paragraf",
        "label": f"§ {number}",
        "eli": f"/eli/test/par_{number}",
        "content_hash": f"otisk-{number}",
    }
    return base | fields


def write_chunks(path: Path, chunks: list[dict[str, Any]]) -> Path:
    """Zapíše chunky jako soubor jednoho znění občanského zákoníku."""
    write_chunk_file(path, ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=chunks))
    return path


def write_chunks_of_other_act(path: Path, chunks: list[dict[str, Any]]) -> Path:
    write_chunk_file(path, replace(OTHER_ACT_FILE, chunks=chunks))
    return path


def open_table(db_path: Path) -> Any:
    return lancedb.connect(str(db_path)).open_table(TABLE_NAME)


def stored_rows(db_path: Path) -> dict[str, dict[str, Any]]:
    rows = open_table(db_path).to_arrow().to_pylist()
    return {row["id"]: row for row in rows}


def metadata(db_path: Path) -> SqliteMetadataStore:
    return SqliteMetadataStore(db_path / "metadata.sqlite")


def create_table_without_manifest(db_path: Path) -> None:
    """Databáze, jak ji vytvářel indexer před zavedením manifestu."""
    schema = indexer.make_schema(FakeEmbeddings.create())
    lancedb.connect(str(db_path)).create_table(TABLE_NAME, schema=schema)


def embedded_texts(fake: FakeOllama) -> list[str]:
    """Všechny embedované texty kromě zkušebního volání při připojení."""
    return [text for batch in fake.embedded_batches[1:] for text in batch]


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "law_db"


@pytest.fixture
def chunks_file(tmp_path: Path) -> Path:
    return tmp_path / "chunks.json"


# ---------------------------------------------------------------------------
# load_chunks
# ---------------------------------------------------------------------------


def test_load_chunks_merges_files_in_given_order(tmp_path: Path) -> None:
    first = write_chunks(tmp_path / "first.json", [chunk("1"), chunk("2")])
    second = write_chunks(tmp_path / "second.json", [chunk("3")])

    chunks = load_chunks([second, first])

    assert [c["number"] for c in chunks] == ["3", "1", "2"]


def test_load_chunks_keeps_first_occurrence_of_duplicate_id(tmp_path: Path) -> None:
    first = write_chunks(tmp_path / "first.json", [chunk("1", "první")])
    second = write_chunks(tmp_path / "second.json", [chunk("1", "druhý"), chunk("2")])

    chunks = load_chunks([first, second])

    assert [(c["number"], c["text"]) for c in chunks] == [("1", "první"), ("2", "Text paragrafu.")]


def test_load_chunks_reports_skipped_duplicates_per_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_chunks(tmp_path / "first.json", [chunk("1")])
    second = write_chunks(tmp_path / "second.json", [chunk("1"), chunk("2")])

    load_chunks([first, second])

    assert "second.json: 2 chunků (1 duplikátů přeskočeno)" in capsys.readouterr().out


def test_load_chunks_reads_chunks_of_a_file_with_act_and_version() -> None:
    chunks = load_chunks([OZ_EXCERPT])

    assert [c["id"] for c in chunks] == OZ_EXCERPT_IDS


def test_load_chunks_rejects_a_file_in_the_old_format() -> None:
    with pytest.raises(ChunkFileError, match="starém formátu"):
        load_chunks([OZ_EXCERPT, OLD_FORMAT_EXCERPT])


def test_index_accepts_the_file_written_by_the_esbirka_chunker(
    fake_ollama: FakeOllama, oz_catalog: EsbirkaCatalog, db_path: Path, chunks_file: Path
) -> None:
    chunker_esbirka.main([OZ, "--date", "2026-11-27", "-o", str(chunks_file)], oz_catalog, TODAY)

    index([chunks_file], db_path)

    assert [row["number"] for row in stored_rows(db_path).values()] == [
        "1", "2", "3", "30", "31", "32"
    ]  # fmt: skip


# ---------------------------------------------------------------------------
# index — schéma a připojení k modelu
# ---------------------------------------------------------------------------


def test_index_creates_law_chunks_table_with_fixed_columns(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    assert open_table(db_path).schema.names == STORED_COLUMNS


def test_index_stores_every_chunk_of_the_input(fake_ollama: FakeOllama, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_index_takes_vector_dimension_from_the_model(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    assert open_table(db_path).schema.field("vector").type.list_size == FAKE_DIMENSIONS


def test_index_creates_model_with_given_name_and_host(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model="bge-m3", ollama_host="http://ollama:11434")

    assert fake_ollama.created_with == [{"name": "bge-m3", "host": "http://ollama:11434"}]


def test_index_probes_the_model_with_one_text_before_embedding_chunks(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    assert fake_ollama.embedded_batches[0] == CONNECTION_PROBE


def test_index_exits_with_status_1_when_model_is_unreachable(
    fake_ollama: FakeOllama, db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_ollama.connection_error = ConnectionError("Connection refused")

    with pytest.raises(SystemExit) as exit_info:
        index([OZ_EXCERPT], db_path, model="nomic-embed-text")

    assert exit_info.value.code == 1
    assert "ollama pull nomic-embed-text" in capsys.readouterr().err


def test_index_propagates_embedding_error_inside_a_batch(
    fake_ollama: FakeOllama,
    db_path: Path,
    chunks_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_on_chunks(self: FakeEmbeddings, texts: Any, *args: Any, **kwargs: Any) -> Any:
        if list(texts) != CONNECTION_PROBE:
            raise RuntimeError("model spadl")
        return [fake_vector(text) for text in texts]

    monkeypatch.setattr(FakeEmbeddings, "generate_embeddings", fail_on_chunks)

    with pytest.raises(RuntimeError, match="model spadl"):
        index([write_chunks(chunks_file, [chunk("1")])], db_path)


# ---------------------------------------------------------------------------
# index — co se embeduje a co se uloží
# ---------------------------------------------------------------------------


def test_index_embeds_embed_text_of_the_chunk(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", "text", embed_text="nadpis\ntext")])

    index([chunks_file], db_path)

    assert embedded_texts(fake_ollama) == ["nadpis\ntext"]


@pytest.mark.parametrize("embed_text", [None, ""])
def test_index_embeds_text_when_embed_text_is_missing_or_empty(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path, embed_text: str | None
) -> None:
    write_chunks(chunks_file, [chunk("1", "jen text", embed_text=embed_text)])

    index([chunks_file], db_path)

    assert embedded_texts(fake_ollama) == ["jen text"]
    assert stored_rows(db_path)["test_§_1"]["embed_text"] == "jen text"


def test_index_stores_vector_computed_from_embed_text(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", embed_text="nadpis\ntext")])

    index([chunks_file], db_path)

    assert stored_rows(db_path)["test_§_1"]["vector"] == pytest.approx(fake_vector("nadpis\ntext"))


def test_index_stores_missing_heading_as_empty_string(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    without_heading = chunk("1")
    del without_heading["heading"]
    write_chunks(chunks_file, [without_heading, chunk("2", heading=None)])

    index([chunks_file], db_path)

    assert [row["heading"] for row in stored_rows(db_path).values()] == ["", ""]


def test_index_falls_back_to_context_heading_for_missing_breadcrumb(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", breadcrumb="", context_heading="HLAVA I")])

    index([chunks_file], db_path)

    assert stored_rows(db_path)["test_§_1"]["breadcrumb"] == "HLAVA I"


def test_index_stores_empty_breadcrumb_when_no_context_is_given(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", breadcrumb=None)])

    index([chunks_file], db_path)

    assert stored_rows(db_path)["test_§_1"]["breadcrumb"] == ""


def test_index_stores_act_version_and_validity_of_each_chunk(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    row = stored_rows(db_path)[OZ_EXCERPT_IDS[0]]
    assert (row["act_id"], row["version_id"], row["act_citation"]) == (
        "cz/sb/2012/89",
        "cz/sb/2012/89/2026-01-01",
        "89/2012 Sb.",
    )
    assert (row["valid_from"], row["valid_to"]) == ("2026-01-01", "2026-12-31")
    assert row["source"] == "e-Sbírka sb/2012/89/2026-01-01"


def test_index_stores_identification_and_content_hash_of_the_unit(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    row = stored_rows(db_path)[OZ_EXCERPT_IDS[2]]
    assert (row["unit"], row["label"], row["part"], row["part_count"]) == (
        "paragraf",
        "§ 2079",
        1,
        1,
    )
    assert row["eli"] == f"/eli/{OZ_EXCERPT_IDS[2]}"
    assert row["content_hash"] == "be6384a18a6ff162ab27c58bd2eedd8e90edaae8691c6d1f9ee59c309b0cc83a"


def test_index_takes_validity_from_the_version_of_the_file(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    open_ended = replace(OZ_ACT_VERSION, valid_from="2027-01-01", valid_to=None)
    stale_validity = chunk("1", valid_from="2026-01-01", valid_to="2026-12-31")
    write_chunk_file(chunks_file, ChunkFile(OZ_ACT, open_ended, [stale_validity]))

    index([chunks_file], db_path)

    row = stored_rows(db_path)["test_§_1"]
    assert (row["valid_from"], row["valid_to"]) == ("2027-01-01", None)


def test_index_numbers_chunks_in_the_order_of_the_file(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("30"), chunk("4"), chunk("100")])

    index([chunks_file], db_path)

    rows = stored_rows(db_path)
    assert [rows[f"test_§_{number}"]["ordinal"] for number in ("30", "4", "100")] == [1, 2, 3]


def test_index_stores_group_heading_and_footnotes_missing_in_the_first_chunk(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    """LanceDB bere sloupce dávky z prvního řádku; co v něm chybí, zahodí i dalším."""
    annotated = chunk("2", group_heading="Nezletilí", footnotes=["1) Poznámka."])
    write_chunks(chunks_file, [chunk("1"), annotated])

    index([chunks_file], db_path)

    rows = stored_rows(db_path)
    assert (rows["test_§_1"]["group_heading"], rows["test_§_1"]["footnotes"]) == ("", [])
    assert (rows["test_§_2"]["group_heading"], rows["test_§_2"]["footnotes"]) == (
        "Nezletilí",
        ["1) Poznámka."],
    )


def test_index_stores_a_chunk_without_parts_as_a_single_part(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1")])

    index([chunks_file], db_path)

    row = stored_rows(db_path)["test_§_1"]
    assert (row["part"], row["part_count"]) == (1, 1)


def test_known_defect_index_fails_on_chunk_without_char_count(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    without_char_count = chunk("1")
    del without_char_count["char_count"]
    write_chunks(chunks_file, [without_char_count])

    with pytest.raises(KeyError, match="char_count"):
        index([chunks_file], db_path)


def test_index_truncates_long_embed_text_for_the_model_only(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    long_text = "a" * (MAX_EMBED_CHARS + 100)
    write_chunks(chunks_file, [chunk("1", long_text)])

    index([chunks_file], db_path)

    assert embedded_texts(fake_ollama) == [long_text[:MAX_EMBED_CHARS]]
    row = stored_rows(db_path)["test_§_1"]
    assert row["text"] == long_text
    assert row["embed_text"] == long_text


def test_index_embeds_chunks_in_batches_of_given_size(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk(str(number)) for number in range(1, 6)])

    index([chunks_file], db_path, batch_size=2)

    assert [len(batch) for batch in fake_ollama.embedded_batches[1:]] == [2, 2, 1]


def test_index_reports_ann_index_failure_as_warning_and_keeps_rows(
    fake_ollama: FakeOllama, db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index([OZ_EXCERPT], db_path)

    assert "Varování: index se nepodařilo vytvořit" in capsys.readouterr().out
    assert open_table(db_path).count_rows() == len(OZ_EXCERPT_IDS)


# ---------------------------------------------------------------------------
# index — přeskakování paragrafů
# ---------------------------------------------------------------------------


def test_index_skips_the_given_unit(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("3079"), chunk("3080"), chunk("3081")])

    index([chunks_file], db_path, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["test_§_3079", "test_§_3081"]


def test_index_skips_the_unit_only_in_the_given_act(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    civil_code = write_chunks(tmp_path / "oz.json", [chunk("3080")])
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("3080", id="other_3080")])

    index([civil_code, other_act], db_path, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["other_3080"]


def test_index_skips_only_the_given_kind_of_unit(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("3080"), chunk("3080", id="article", unit="clanek")])

    index([chunks_file], db_path, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["article"]


def test_index_skips_every_part_of_a_skipped_unit(
    fake_ollama: FakeOllama, db_path: Path, chunks_file: Path
) -> None:
    parts = [chunk("3080", id=f"par_3080#{part}", part=part, part_count=2) for part in (1, 2)]
    write_chunks(chunks_file, [*parts, chunk("3081")])

    index([chunks_file], db_path, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["test_§_3081"]


# ---------------------------------------------------------------------------
# index — existující tabulka
# ---------------------------------------------------------------------------


def test_index_adds_only_new_ids_to_existing_table(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "first.json", [chunk("1")])], db_path)
    fake_ollama.embedded_batches.clear()

    index([write_chunks(tmp_path / "second.json", [chunk("1"), chunk("2", "nový")])], db_path)

    assert embedded_texts(fake_ollama) == ["nový"]
    assert sorted(stored_rows(db_path)) == ["test_§_1", "test_§_2"]


def test_index_does_not_embed_anything_when_all_ids_exist(
    fake_ollama: FakeOllama, db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index([OZ_EXCERPT], db_path)
    fake_ollama.embedded_batches.clear()

    index([OZ_EXCERPT], db_path)

    assert fake_ollama.embedded_batches == [CONNECTION_PROBE]
    assert "Nic nového k indexování." in capsys.readouterr().out


def test_known_defect_index_keeps_stale_content_of_existing_id(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1", "původní znění")])], db_path)

    index([write_chunks(tmp_path / "new.json", [chunk("1", "novelizované znění")])], db_path)

    assert stored_rows(db_path)["test_§_1"]["text"] == "původní znění"


def test_index_with_recreate_replaces_existing_table(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1", "původní znění")])], db_path)

    index(
        [write_chunks(tmp_path / "new.json", [chunk("2", "jiný předpis")])],
        db_path,
        recreate=True,
    )

    assert sorted(stored_rows(db_path)) == ["test_§_2"]


def test_index_with_recreate_keeps_the_table_when_an_input_is_in_the_old_format(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    with pytest.raises(ChunkFileError):
        index([OLD_FORMAT_EXCERPT], db_path, recreate=True)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


# ---------------------------------------------------------------------------
# index — manifest, akty a znění
# ---------------------------------------------------------------------------


def test_index_writes_the_manifest_of_a_new_database(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    assert metadata(db_path).manifest() == MANIFEST


def test_index_registers_the_act_and_version_of_each_file(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])

    index([OZ_EXCERPT, other_act], db_path)

    store = metadata(db_path)
    assert store.acts() == [OZ_ACT, OTHER_ACT_FILE.act]
    assert store.versions(OZ_ACT.act_id) == [replace(OZ_ACT_VERSION, retrieved_on="2026-11-29")]
    assert store.versions(OTHER_ACT_FILE.act.act_id) == [OTHER_ACT_FILE.version]


def test_index_registers_the_version_of_a_file_added_to_an_existing_database(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    index([write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])], db_path)

    assert metadata(db_path).acts() == [OZ_ACT, OTHER_ACT_FILE.act]


def test_index_refuses_a_database_without_manifest(fake_ollama: FakeOllama, db_path: Path) -> None:
    create_table_without_manifest(db_path)

    with pytest.raises(IncompatibleDatabaseError, match=r"nemá manifest.*--recreate"):
        index([OZ_EXCERPT], db_path)

    assert open_table(db_path).count_rows() == 0


@pytest.mark.parametrize(
    "built_with",
    [
        replace(MANIFEST, schema_version=1),
        replace(MANIFEST, embedding_model="bge-m3"),
        replace(MANIFEST, embedding_dimensions=1024),
    ],
)
def test_index_refuses_a_database_built_with_another_schema_or_model(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path, built_with: Manifest
) -> None:
    index([OZ_EXCERPT], db_path)
    metadata(db_path).reset(built_with)

    with pytest.raises(IncompatibleDatabaseError, match="--recreate"):
        index([write_chunks(tmp_path / "new.json", [chunk("1")])], db_path)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_index_names_both_models_when_refusing_the_database(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)

    with pytest.raises(IncompatibleDatabaseError) as error:
        index([OZ_EXCERPT], db_path, model="bge-m3")

    assert "schéma 2, model nomic-embed-text, 8 dimenzí" in str(error.value)
    assert "schéma 2, model bge-m3, 8 dimenzí" in str(error.value)


def test_index_with_recreate_replaces_the_manifest_and_forgets_acts(
    fake_ollama: FakeOllama, db_path: Path, tmp_path: Path
) -> None:
    index([OZ_EXCERPT], db_path)
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])

    index([other_act], db_path, model="bge-m3", recreate=True)

    store = metadata(db_path)
    assert store.manifest() == replace(MANIFEST, embedding_model="bge-m3")
    assert store.acts() == [OTHER_ACT_FILE.act]


def test_index_with_recreate_rebuilds_a_database_without_manifest(
    fake_ollama: FakeOllama, db_path: Path
) -> None:
    create_table_without_manifest(db_path)

    index([OZ_EXCERPT], db_path, recreate=True)

    assert metadata(db_path).manifest() == MANIFEST
    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_rerun_after_a_failed_embedding_completes_the_index(
    fake_ollama: FakeOllama, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_on_chunks(self: FakeEmbeddings, texts: Any, *args: Any, **kwargs: Any) -> Any:
        if list(texts) != CONNECTION_PROBE:
            raise RuntimeError("model spadl")
        return [fake_vector(text) for text in texts]

    with monkeypatch.context() as broken_model:
        broken_model.setattr(FakeEmbeddings, "generate_embeddings", fail_on_chunks)
        with pytest.raises(RuntimeError, match="model spadl"):
            index([OZ_EXCERPT], db_path)

    index([OZ_EXCERPT], db_path)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)
    assert metadata(db_path).acts() == [OZ_ACT]


# ---------------------------------------------------------------------------
# dry_run
# ---------------------------------------------------------------------------


def test_dry_run_reports_count_and_char_statistics(
    chunks_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_chunks(chunks_file, [chunk("1", "a" * 10), chunk("2", "b" * 30), chunk("3", "c" * 20)])

    dry_run([chunks_file])

    output = capsys.readouterr().out
    assert "Celkem chunků: 3" in output
    assert "Průměr: 20 znaků" in output
    assert "Min: 10 (§ 1)" in output
    assert "Max: 30 (§ 2)" in output


def test_dry_run_shows_embed_text_sample_of_paragraph_1200(
    chunks_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_chunks(chunks_file, [chunk("1200", embed_text="Ukázkový embed text")])

    dry_run([chunks_file])

    assert "Ukázkový embed text" in capsys.readouterr().out


def test_dry_run_does_not_touch_the_model(fake_ollama: FakeOllama) -> None:
    dry_run([OZ_EXCERPT])

    assert fake_ollama.created_with == []


def test_known_defect_dry_run_fails_on_empty_input(chunks_file: Path) -> None:
    write_chunks(chunks_file, [])

    with pytest.raises(ZeroDivisionError):
        dry_run([chunks_file])


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


@pytest.fixture
def index_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: calls.append(arguments))
    return calls


def run_cli(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr("sys.argv", ["indexer.py", *arguments])
    indexer.main()


def test_main_exits_with_status_1_for_missing_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "missing.json"

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(missing))

    assert exit_info.value.code == 1
    assert f"Chyba: {missing} neexistuje." in capsys.readouterr().err


def test_main_passes_defaults_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]]
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT))

    assert index_calls == [
        {
            "chunk_paths": [OZ_EXCERPT],
            "db_path": Path("./law_db"),
            "model": "nomic-embed-text",
            "ollama_host": "http://localhost:11434",
            "recreate": False,
            "batch_size": 32,
            "skip_units": {OZ_PARAGRAPH_3080},
        }
    ]


def test_main_passes_options_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    run_cli(
        monkeypatch,
        str(OZ_EXCERPT),
        str(OLD_FORMAT_EXCERPT),
        "--db", str(tmp_path / "db"),
        "--model", "bge-m3",
        "--ollama-host", "http://ollama:11434",
        "--recreate",
        "--batch-size", "8",
        "--skip", "cz/sb/2012/89:paragraf:1", "cz/sb/2012/90:clanek:2",
    )  # fmt: skip

    assert index_calls == [
        {
            "chunk_paths": [OZ_EXCERPT, OLD_FORMAT_EXCERPT],
            "db_path": tmp_path / "db",
            "model": "bge-m3",
            "ollama_host": "http://ollama:11434",
            "recreate": True,
            "batch_size": 8,
            "skip_units": {
                UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "1"),
                UnitRef("cz/sb/2012/90", UnitKind.ARTICLE, "2"),
            },
        }
    ]


def test_main_with_empty_skip_disables_skipping(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]]
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--skip")

    assert index_calls[0]["skip_units"] is None


def test_main_rejects_a_skip_entry_that_names_no_act(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--skip", "3080")

    assert exit_info.value.code == 2
    assert "Jednotka '3080' nemá tvar AKT:JEDNOTKA:ČÍSLO." in capsys.readouterr().err
    assert index_calls == []


def test_main_with_dry_run_does_not_index(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--dry-run")

    assert index_calls == []
    assert f"Celkem chunků: {len(OZ_EXCERPT_IDS)}" in capsys.readouterr().out


@pytest.mark.parametrize("mode", [[], ["--dry-run"]])
def test_main_reports_a_file_in_the_old_format_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    fake_ollama: FakeOllama,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    mode: list[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OLD_FORMAT_EXCERPT), "--db", str(tmp_path / "db"), *mode)

    assert exit_info.value.code == 1
    assert "Chyba: oz_docx_excerpt.json je ve starém formátu" in capsys.readouterr().err


def test_main_reports_an_incompatible_database_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    fake_ollama: FakeOllama,
    db_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    create_table_without_manifest(db_path)

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--db", str(db_path))

    assert exit_info.value.code == 1
    assert f"Chyba: Databáze {db_path} nemá manifest" in capsys.readouterr().err


def test_main_with_dry_run_creates_no_database(
    monkeypatch: pytest.MonkeyPatch, db_path: Path
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--db", str(db_path), "--dry-run")

    assert not db_path.exists()
