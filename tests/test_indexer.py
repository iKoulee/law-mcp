"""
Charakterizační testy indexeru.

Zachycují chování `indexer.py` tak, jak je, než se začne měnit (datový model,
embedding bez Ollamy, detekce změn). Známé vady jsou v názvu testu označené
`known_defect`. Model nahrazuje fixture `model` s `FakeEncoder` z conftest.py,
v testech CLI falešné knihovny `sentence_transformers` a falešná Ollama `ollama_server`.
LanceDB je skutečná v `tmp_path`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import lancedb
import pytest

import chunker_esbirka
import indexer
from act_aliases import DEFAULT_ALIASES_FILE, read_aliases
from act_catalog import ActCatalog, write_act_catalog
from chunk_file import ChunkFile, ChunkFileError, read_chunk_file, write_chunk_file
from chunk_table import ChunkTable
from conftest import (
    CHUNK_FIXTURES,
    FAKE_DIMENSIONS,
    FAKE_PROFILE,
    OZ,
    OZ_ACT,
    OZ_ACT_VERSION,
    TODAY,
    FailingEncoder,
    FakeEncoder,
    FakeHubModel,
    FakeOllamaServer,
    FakeSentenceTransformers,
    create_table_migration,
    fake_vector,
)
from embedding import EmbeddingModel, EmbeddingProfile, Encoding, PrefixingEmbedder
from esbirka_catalog import EsbirkaCatalog
from fulltext_analysis import ANALYZER, search_terms
from indexer import (
    TABLE_NAME,
    DuplicateCatalogError,
    IncompatibleDatabaseError,
    dry_run,
    index,
    load_chunks,
)
from law_model import (
    SCHEMA_VERSION,
    Amendment,
    Manifest,
    Reference,
    ReferenceKind,
    UnitKind,
    UnitRef,
)
from metadata_store import SqliteMetadataStore
from version_catalog import (
    WITHDRAWAL_ALLOWANCE,
    ImplausibleCatalogError,
    Validity,
    VersionCatalog,
    write_catalog,
)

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
ACT_CATALOG = ActCatalog(
    source_system="esbirka",
    acts=[OZ_ACT, OTHER_ACT_FILE.act],
    amendments=[Amendment(OTHER_ACT_FILE.act.act_id, OZ_ACT.act_id, "2026-01-01")],
)
MANIFEST = Manifest(schema_version=SCHEMA_VERSION, embedding=FAKE_PROFILE, analyzer=ANALYZER)
MEASURED_BGE_COMMIT = "5617a9f61b028005a4858fdac845db406aefb181"
NEWER_BGE_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
DEFAULT_PROFILE = EmbeddingProfile(
    backend="sentence-transformers",
    model="BAAI/bge-m3",
    revision=MEASURED_BGE_COMMIT,
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)
BGE_PROFILE = EmbeddingProfile(
    backend="ollama",
    model="bge-m3:latest",
    revision="sha256:bge",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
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
    "search_text",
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


def write_chunks_of_other_act(
    path: Path, chunks: list[dict[str, Any]], version_id: str = OTHER_ACT_FILE.version.version_id
) -> Path:
    version = replace(OTHER_ACT_FILE.version, version_id=version_id)
    write_chunk_file(path, replace(OTHER_ACT_FILE, version=version, chunks=chunks))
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
    schema = indexer.make_schema(FAKE_DIMENSIONS)
    lancedb.connect(str(db_path)).create_table(TABLE_NAME, schema=schema)


def embedded_texts(encoder: FakeEncoder) -> list[str]:
    return [text for batch in encoder.batches for text in batch]


def model_with(**profile_changes: Any) -> EmbeddingModel:
    """Falešný model, jehož profil se od `FAKE_PROFILE` liší v daných údajích."""
    return EmbeddingModel(
        profile=replace(FAKE_PROFILE, **profile_changes),
        embedder=PrefixingEmbedder(FakeEncoder()),
    )


def broken_model() -> EmbeddingModel:
    return EmbeddingModel(profile=FAKE_PROFILE, embedder=PrefixingEmbedder(FailingEncoder()))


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
    model: EmbeddingModel, oz_catalog: EsbirkaCatalog, db_path: Path, chunks_file: Path
) -> None:
    chunker_esbirka.main([OZ, "--date", "2026-11-27", "-o", str(chunks_file)], oz_catalog, TODAY)

    index([chunks_file], db_path, model)

    assert [row["number"] for row in stored_rows(db_path).values()] == [
        "1", "2", "3", "30", "31", "32"
    ]  # fmt: skip


# ---------------------------------------------------------------------------
# index — schéma a připojení k modelu
# ---------------------------------------------------------------------------


def test_index_creates_law_chunks_table_with_fixed_columns(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

    assert open_table(db_path).schema.names == STORED_COLUMNS


def test_index_stores_every_chunk_of_the_input(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_index_takes_vector_dimension_from_the_model(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model)

    assert open_table(db_path).schema.field("vector").type.list_size == FAKE_DIMENSIONS


def test_index_propagates_embedding_error_inside_a_batch(db_path: Path, chunks_file: Path) -> None:
    with pytest.raises(RuntimeError, match="model spadl"):
        index([write_chunks(chunks_file, [chunk("1")])], db_path, broken_model())


# ---------------------------------------------------------------------------
# index — co se embeduje a co se uloží
# ---------------------------------------------------------------------------


def test_index_embeds_embed_text_of_the_chunk(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", "text", embed_text="nadpis\ntext")])

    index([chunks_file], db_path, model)

    assert embedded_texts(encoder) == ["nadpis\ntext"]


@pytest.mark.parametrize("embed_text", [None, ""])
def test_index_embeds_text_when_embed_text_is_missing_or_empty(
    encoder: FakeEncoder,
    model: EmbeddingModel,
    db_path: Path,
    chunks_file: Path,
    embed_text: str | None,
) -> None:
    write_chunks(chunks_file, [chunk("1", "jen text", embed_text=embed_text)])

    index([chunks_file], db_path, model)

    assert embedded_texts(encoder) == ["jen text"]
    assert stored_rows(db_path)["test_§_1"]["embed_text"] == "jen text"


def test_index_stores_vector_computed_from_embed_text(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", embed_text="nadpis\ntext")])

    index([chunks_file], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["vector"] == pytest.approx(fake_vector("nadpis\ntext"))


def test_index_stores_missing_heading_as_empty_string(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    without_heading = chunk("1")
    del without_heading["heading"]
    write_chunks(chunks_file, [without_heading, chunk("2", heading=None)])

    index([chunks_file], db_path, model)

    assert [row["heading"] for row in stored_rows(db_path).values()] == ["", ""]


def test_index_falls_back_to_context_heading_for_missing_breadcrumb(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", breadcrumb="", context_heading="HLAVA I")])

    index([chunks_file], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["breadcrumb"] == "HLAVA I"


def test_index_stores_empty_breadcrumb_when_no_context_is_given(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", breadcrumb=None)])

    index([chunks_file], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["breadcrumb"] == ""


def test_index_stores_act_version_and_validity_of_each_chunk(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

    row = stored_rows(db_path)[OZ_EXCERPT_IDS[0]]
    assert (row["act_id"], row["version_id"], row["act_citation"]) == (
        "cz/sb/2012/89",
        "cz/sb/2012/89/2026-01-01",
        "89/2012 Sb.",
    )
    assert (row["valid_from"], row["valid_to"]) == ("2026-01-01", "2026-12-31")
    assert row["source"] == "e-Sbírka sb/2012/89/2026-01-01"


def test_index_stores_identification_and_content_hash_of_the_unit(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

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
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    open_ended = replace(OZ_ACT_VERSION, valid_from="2027-01-01", valid_to=None)
    stale_validity = chunk("1", valid_from="2026-01-01", valid_to="2026-12-31")
    write_chunk_file(chunks_file, ChunkFile(OZ_ACT, open_ended, [stale_validity]))

    index([chunks_file], db_path, model)

    row = stored_rows(db_path)["test_§_1"]
    assert (row["valid_from"], row["valid_to"]) == ("2027-01-01", None)


def test_index_numbers_chunks_in_the_order_of_the_file(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("30"), chunk("4"), chunk("100")])

    index([chunks_file], db_path, model)

    rows = stored_rows(db_path)
    assert [rows[f"test_§_{number}"]["ordinal"] for number in ("30", "4", "100")] == [1, 2, 3]


def test_index_stores_group_heading_and_footnotes_missing_in_the_first_chunk(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    """LanceDB bere sloupce dávky z prvního řádku; co v něm chybí, zahodí i dalším."""
    annotated = chunk("2", group_heading="Nezletilí", footnotes=["1) Poznámka."])
    write_chunks(chunks_file, [chunk("1"), annotated])

    index([chunks_file], db_path, model)

    rows = stored_rows(db_path)
    assert (rows["test_§_1"]["group_heading"], rows["test_§_1"]["footnotes"]) == ("", [])
    assert (rows["test_§_2"]["group_heading"], rows["test_§_2"]["footnotes"]) == (
        "Nezletilí",
        ["1) Poznámka."],
    )


def test_index_stores_a_chunk_without_parts_as_a_single_part(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1")])

    index([chunks_file], db_path, model)

    row = stored_rows(db_path)["test_§_1"]
    assert (row["part"], row["part_count"]) == (1, 1)


def test_known_defect_index_fails_on_chunk_without_char_count(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    without_char_count = chunk("1")
    del without_char_count["char_count"]
    write_chunks(chunks_file, [without_char_count])

    with pytest.raises(KeyError, match="char_count"):
        index([chunks_file], db_path, model)


def test_index_stores_the_whole_text_of_a_chunk_the_model_truncated(
    db_path: Path, chunks_file: Path
) -> None:
    long_text = "a" * 100
    truncating = EmbeddingModel(FAKE_PROFILE, PrefixingEmbedder(FakeEncoder(context_chars=10)))
    write_chunks(chunks_file, [chunk("1", long_text)])

    index([chunks_file], db_path, truncating)

    row = stored_rows(db_path)["test_§_1"]
    assert row["text"] == long_text
    assert row["embed_text"] == long_text


def test_index_names_the_chunks_the_model_truncated(
    db_path: Path, chunks_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    truncating = EmbeddingModel(FAKE_PROFILE, PrefixingEmbedder(FakeEncoder(context_chars=10)))
    chunks = [chunk("1", "krátký"), chunk("2", "a" * 11), chunk("3", "malý"), chunk("4", "b" * 11)]
    write_chunks(chunks_file, chunks)

    index([chunks_file], db_path, truncating, batch_size=2)

    printed = capsys.readouterr().out
    assert "Upozornění: 2 chunk(ů) model zkrátil na svůj kontext (512 tokenů)" in printed
    assert "test_§_2" in printed
    assert "test_§_4" in printed
    assert "test_§_1" not in printed


def test_index_names_every_truncated_chunk_that_shares_its_text(
    db_path: Path, chunks_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    truncating = EmbeddingModel(FAKE_PROFILE, PrefixingEmbedder(FakeEncoder(context_chars=10)))
    long_text = "a" * 11
    write_chunks(
        chunks_file, [chunk("1", long_text), chunk("2", long_text, content_hash="otisk-1")]
    )

    index([chunks_file], db_path, truncating)

    printed = capsys.readouterr().out
    assert "Upozornění: 2 chunk(ů) model zkrátil" in printed
    assert "test_§_1" in printed
    assert "test_§_2" in printed


def test_index_summary_names_the_chunks_the_model_truncated(
    db_path: Path, chunks_file: Path
) -> None:
    truncating = EmbeddingModel(FAKE_PROFILE, PrefixingEmbedder(FakeEncoder(context_chars=10)))
    write_chunks(chunks_file, [chunk("1", "krátký"), chunk("2", "a" * 11)])

    summary = index([chunks_file], db_path, truncating)

    assert summary.truncated == ["test_§_2"]


def test_index_embeds_chunks_in_batches_of_given_size(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk(str(number)) for number in range(1, 6)])

    index([chunks_file], db_path, model, batch_size=2)

    assert [len(batch) for batch in encoder.batches] == [2, 2, 1]


def test_index_embeds_a_version_faster_than_the_clock_ticks(
    monkeypatch: pytest.MonkeyPatch, model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    """Hodiny s hrubým rozlišením (Windows) naměří u malého znění nulu."""
    monkeypatch.setattr("indexer.time.time", lambda: 1000.0)
    write_chunks(chunks_file, [chunk("1")])

    index([chunks_file], db_path, model)

    assert sorted(stored_rows(db_path)) == ["test_§_1"]


def test_index_stores_the_search_terms_of_the_embed_text(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", embed_text="Kupní smlouvou se prodávající zavazuje")])

    index([chunks_file], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["search_text"] == " ".join(
        search_terms("Kupní smlouvou se prodávající zavazuje")
    )


def test_index_builds_a_full_text_index_over_the_search_terms(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("1", text="Kupní smlouva"), chunk("2", text="Nájem bytu")])

    index([chunks_file], db_path, model)

    query = " ".join(search_terms("nájem"))
    found = open_table(db_path).search(query, query_type="fts").select(["id"]).to_list()
    assert [row["id"] for row in found] == ["test_§_2"]


def test_index_builds_an_ann_index_over_the_vectors(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model)

    assert ChunkTable(open_table(db_path)).vector_index_type() == "IvfSq"


def test_index_reports_ann_index_failure_as_warning_and_keeps_rows(
    model: EmbeddingModel,
    db_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(table: ChunkTable) -> None:
        raise RuntimeError("málo řádků")

    monkeypatch.setattr(ChunkTable, "build_vector_index", refuse)

    index([OZ_EXCERPT], db_path, model)

    assert "Varování: index se nepodařilo vytvořit" in capsys.readouterr().out
    assert open_table(db_path).count_rows() == len(OZ_EXCERPT_IDS)


# ---------------------------------------------------------------------------
# index — přeskakování paragrafů
# ---------------------------------------------------------------------------


def test_index_skips_the_given_unit(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("3079"), chunk("3080"), chunk("3081")])

    index([chunks_file], db_path, model, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["test_§_3079", "test_§_3081"]


def test_index_skips_the_unit_only_in_the_given_act(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    civil_code = write_chunks(tmp_path / "oz.json", [chunk("3080")])
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("3080", id="other_3080")])

    index([civil_code, other_act], db_path, model, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["other_3080"]


def test_index_skips_only_the_given_kind_of_unit(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    write_chunks(chunks_file, [chunk("3080"), chunk("3080", id="article", unit="clanek")])

    index([chunks_file], db_path, model, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["article"]


def test_index_skips_every_part_of_a_skipped_unit(
    model: EmbeddingModel, db_path: Path, chunks_file: Path
) -> None:
    parts = [chunk("3080", id=f"par_3080#{part}", part=part, part_count=2) for part in (1, 2)]
    write_chunks(chunks_file, [*parts, chunk("3081")])

    index([chunks_file], db_path, model, skip_units={OZ_PARAGRAPH_3080})

    assert sorted(stored_rows(db_path)) == ["test_§_3081"]


# ---------------------------------------------------------------------------
# index — existující tabulka
# ---------------------------------------------------------------------------


def test_index_adds_only_new_ids_to_existing_table(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "first.json", [chunk("1")])], db_path, model)
    encoder.batches.clear()

    index(
        [write_chunks(tmp_path / "second.json", [chunk("1"), chunk("2", "nový")])], db_path, model
    )

    assert embedded_texts(encoder) == ["nový"]
    assert sorted(stored_rows(db_path)) == ["test_§_1", "test_§_2"]


def test_index_does_not_embed_anything_when_all_ids_exist(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index([OZ_EXCERPT], db_path, model)
    encoder.batches.clear()

    index([OZ_EXCERPT], db_path, model)

    assert encoder.batches == []
    assert "Nic nového k indexování." in capsys.readouterr().out


def test_index_replaces_a_chunk_whose_content_hash_changed(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1", "původní znění")])], db_path, model)
    encoder.batches.clear()
    amended = chunk("1", "opravené znění", content_hash="otisk-opravy")

    index([write_chunks(tmp_path / "new.json", [amended])], db_path, model)

    row = stored_rows(db_path)["test_§_1"]
    assert (row["text"], row["content_hash"]) == ("opravené znění", "otisk-opravy")
    assert row["vector"] == pytest.approx(fake_vector("opravené znění"))
    assert embedded_texts(encoder) == ["opravené znění"]


def test_index_removes_a_chunk_that_disappeared_from_its_version(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1"), chunk("2")])], db_path, model)

    index([write_chunks(tmp_path / "new.json", [chunk("1")])], db_path, model)

    assert sorted(stored_rows(db_path)) == ["test_§_1"]


def test_index_updates_validity_of_a_version_without_embedding_again(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1")])], db_path, model)
    encoder.batches.clear()
    ended = replace(OZ_ACT_VERSION, valid_to="2026-06-30")
    path = tmp_path / "ended.json"
    write_chunk_file(path, ChunkFile(act=OZ_ACT, version=ended, chunks=[chunk("1")]))

    index([path], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["valid_to"] == "2026-06-30"
    assert metadata(db_path).versions(OZ_ACT.act_id) == [ended]
    assert encoder.batches == []


def test_index_rewrites_a_row_whose_derived_column_changed_without_embedding_again(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1")])], db_path, model)
    encoder.batches.clear()

    index([write_chunks(tmp_path / "new.json", [chunk("1", source="nový zdroj")])], db_path, model)

    assert stored_rows(db_path)["test_§_1"]["source"] == "nový zdroj"
    assert encoder.batches == []


def test_index_keeps_versions_missing_in_its_input(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "oz.json", [chunk("1")])], db_path, model)

    index([write_chunks_of_other_act(tmp_path / "other.json", [chunk("9")])], db_path, model)

    assert sorted(stored_rows(db_path)) == ["test_§_1", "test_§_9"]


def test_index_takes_the_stored_vector_of_an_unchanged_text_in_a_new_version(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "oz.json", [chunk("1", "beze změny")])], db_path, model)
    encoder.batches.clear()
    same_text = chunk("1", "beze změny", id="test_§_1_2027")

    index([write_chunks_of_other_act(tmp_path / "next.json", [same_text])], db_path, model)

    assert encoder.batches == []
    assert stored_rows(db_path)["test_§_1_2027"]["vector"] == pytest.approx(
        fake_vector("beze změny")
    )


def test_index_embeds_a_text_repeated_in_one_run_once(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    current = write_chunks(tmp_path / "oz.json", [chunk("1", "stejný text")])
    future = write_chunks_of_other_act(
        tmp_path / "next.json", [chunk("1", "stejný text", id="test_§_1_2027")]
    )

    index([current, future], db_path, model)

    assert embedded_texts(encoder) == ["stejný text"]
    assert sorted(stored_rows(db_path)) == ["test_§_1", "test_§_1_2027"]


def catalog_listing(*files: ChunkFile) -> VersionCatalog:
    """Katalog, který vede právě znění daných souborů, s jejich platností."""
    return VersionCatalog(
        source_system="esbirka",
        versions={
            file.version.version_id: Validity(file.version.valid_from, file.version.valid_to)
            for file in files
        },
    )


def test_index_with_catalog_removes_a_version_the_catalog_no_longer_lists(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9")])
    index([oz, other], db_path, model)

    index([other], db_path, model, catalogs=[catalog_listing(OTHER_ACT_FILE)])

    assert sorted(stored_rows(db_path)) == ["test_§_9"]
    assert metadata(db_path).acts() == [OTHER_ACT_FILE.act]


def test_index_with_catalog_ends_validity_of_a_version_missing_in_its_input(
    encoder: FakeEncoder, model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "oz.json", [chunk("1")])], db_path, model)
    encoder.batches.clear()
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9", "jiný předpis")])
    ended = replace(OZ_ACT_VERSION, valid_to="2026-06-30")
    catalog = catalog_listing(replace(OTHER_ACT_FILE, version=ended), OTHER_ACT_FILE)

    index([other], db_path, model, catalogs=[catalog])

    assert stored_rows(db_path)["test_§_1"]["valid_to"] == "2026-06-30"
    assert metadata(db_path).versions(OZ_ACT.act_id) == [ended]
    assert embedded_texts(encoder) == ["jiný předpis"]


EU_ACT_FILE = ChunkFile(
    act=replace(
        OZ_ACT,
        act_id="eu/reg/2014/910",
        source_system="eurlex",
        source_key="32014R0910",
        jurisdiction="eu",
        collection=None,
        citation="nařízení (EU) č. 910/2014",
    ),
    version=replace(
        OZ_ACT_VERSION, act_id="eu/reg/2014/910", version_id="eu/reg/2014/910/2024-10-18"
    ),
    chunks=[],
)


def test_catalogs_of_two_sources_each_review_their_own_versions(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    eu = tmp_path / "eu.json"
    write_chunk_file(eu, replace(EU_ACT_FILE, chunks=[chunk("5", id="eu_čl_5")]))
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9")])
    index([oz, eu, other], db_path, model)
    ended_oz = replace(OZ_ACT_VERSION, valid_to="2026-06-30")
    ended_eu = replace(EU_ACT_FILE.version, valid_to="2026-07-31")
    esbirka = catalog_listing(replace(OTHER_ACT_FILE, version=ended_oz), OTHER_ACT_FILE)
    eurlex = VersionCatalog(
        source_system="eurlex",
        versions={ended_eu.version_id: Validity(ended_eu.valid_from, ended_eu.valid_to)},
    )

    summary = index([other], db_path, model, catalogs=[esbirka, eurlex])

    assert sorted(summary.revalidated) == [ended_oz.version_id, ended_eu.version_id]
    assert stored_rows(db_path)["eu_čl_5"]["valid_to"] == "2026-07-31"
    assert stored_rows(db_path)["test_§_1"]["valid_to"] == "2026-06-30"


def test_index_refuses_two_catalogs_of_one_source_before_changing_anything(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9")])
    index([oz, other], db_path, model)
    catalog = catalog_listing(OTHER_ACT_FILE)

    with pytest.raises(DuplicateCatalogError, match="esbirka"):
        index([other], db_path, model, catalogs=[catalog, catalog])

    assert sorted(stored_rows(db_path)) == ["test_§_1", "test_§_9"]


def test_index_refuses_an_implausible_catalog_before_changing_anything(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    index([oz], db_path, model)
    amended = write_chunks(tmp_path / "amended.json", [chunk("1", "nový", content_hash="nový")])
    empty_catalog = VersionCatalog(source_system="esbirka", versions={})

    with pytest.raises(ImplausibleCatalogError):
        index([amended], db_path, model, catalogs=[empty_catalog])

    assert stored_rows(db_path)["test_§_1"]["text"] == "Text paragrafu."


def test_index_withdraws_more_versions_than_the_limit_when_allowed(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    many = [
        write_chunks_of_other_act(
            tmp_path / f"{number}.json",
            [chunk(str(number), id=f"test_§_{number}")],
            version_id=f"cz/sb/2099/1/{number}",
        )
        for number in range(WITHDRAWAL_ALLOWANCE + 1)
    ]
    oz = write_chunks(tmp_path / "oz.json", [chunk("oz")])
    index([oz, *many], db_path, model)
    only_oz = catalog_listing(ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=[]))

    summary = index([oz], db_path, model, catalogs=[only_oz], allowed_withdrawals=len(many))

    assert len(summary.withdrawn) == len(many)
    assert sorted(stored_rows(db_path)) == ["test_§_oz"]


def test_index_summarizes_new_changed_and_unchanged_versions(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9", "jiný předpis")])
    index([oz], db_path, model)
    amended = write_chunks(tmp_path / "amended.json", [chunk("1"), chunk("2", "nový")])

    summary = index([amended, other], db_path, model)

    assert summary.new == [OTHER_ACT_FILE.version.version_id]
    assert summary.changed == [OZ_ACT_VERSION.version_id]
    assert (summary.unchanged, summary.embedded, summary.reused) == (0, 2, 1)


def test_index_compacts_the_table_after_writing_versions(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9", "jiný předpis")])

    index([oz, other], db_path, model)

    assert open_table(db_path).stats()["fragment_stats"]["num_fragments"] == 1


def test_index_removes_the_table_versions_superseded_longer_than_the_grace_ago(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    other = write_chunks_of_other_act(tmp_path / "other.json", [chunk("9", "jiný předpis")])

    index([oz, other], db_path, model, version_grace=timedelta(0))

    table = open_table(db_path)
    assert [listed["version"] for listed in table.list_versions()] == [table.version]


def test_index_keeps_the_table_versions_a_running_query_may_still_read(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    oz = write_chunks(tmp_path / "oz.json", [chunk("1")])
    index([oz], db_path, model)
    before = open_table(db_path).version
    amended = write_chunks(tmp_path / "amended.json", [chunk("1", "změněný")])

    index([amended], db_path, model)

    assert before in [listed["version"] for listed in open_table(db_path).list_versions()]


def test_index_with_recreate_replaces_existing_table(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([write_chunks(tmp_path / "old.json", [chunk("1", "původní znění")])], db_path, model)

    index(
        [write_chunks(tmp_path / "new.json", [chunk("2", "jiný předpis")])],
        db_path,
        model,
        recreate=True,
    )

    assert sorted(stored_rows(db_path)) == ["test_§_2"]


def test_index_with_recreate_keeps_the_table_when_an_input_is_in_the_old_format(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

    with pytest.raises(ChunkFileError):
        index([OLD_FORMAT_EXCERPT], db_path, model, recreate=True)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


# ---------------------------------------------------------------------------
# index — manifest, akty a znění
# ---------------------------------------------------------------------------


def test_index_writes_the_manifest_of_a_new_database(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model)

    assert metadata(db_path).manifest() == MANIFEST


def test_index_registers_the_outline_of_each_version(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model)

    outline = metadata(db_path).outline(OZ_ACT_VERSION.version_id)
    assert [(entry.division.title, entry.unit_count) for entry in outline[:4]] == [
        ("ČÁST PRVNÍ OBECNÁ ČÁST", 2),
        ("HLAVA I PŘEDMĚT ÚPRAVY A JEJÍ ZÁKLADNÍ ZÁSADY", 2),
        ("Díl 1 Soukromé právo", 2),
        ("ČÁST ČTVRTÁ RELATIVNÍ MAJETKOVÁ PRÁVA", 1),
    ]


def test_index_registers_the_references_of_each_version(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    to_vat = Reference(
        UnitKind.PARAGRAPH,
        "1",
        "cz/sb/2004/235",
        UnitKind.PARAGRAPH,
        "57",
        ReferenceKind.REFERENCE,
        "§ 57 zákona o dani z přidané hodnoty",
    )
    path = tmp_path / "chunks.json"
    write_chunk_file(path, ChunkFile(OZ_ACT, OZ_ACT_VERSION, [chunk("1")], references=(to_vat,)))

    index([path], db_path, model)

    store = metadata(db_path)
    assert store.references_from(OZ_ACT_VERSION.version_id, UnitKind.PARAGRAPH, "1") == [to_vat]


def test_index_stores_the_given_aliases(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model, aliases={OZ_ACT.act_id: ["OZ"]})

    assert metadata(db_path).aliases() == {OZ_ACT.act_id: ["OZ"]}


def test_index_stores_the_given_catalog_of_all_acts(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model, act_catalogs=[ACT_CATALOG])

    store = metadata(db_path)
    assert store.catalog_acts() == ACT_CATALOG.acts
    assert store.amendments_of(OZ_ACT.act_id) == ACT_CATALOG.amendments


def test_index_stores_the_catalogs_of_all_acts_of_two_sources(
    model: EmbeddingModel, db_path: Path
) -> None:
    eurlex = ActCatalog(source_system="eurlex", acts=[EU_ACT_FILE.act], amendments=[])

    index([OZ_EXCERPT], db_path, model, act_catalogs=[ACT_CATALOG, eurlex])

    assert metadata(db_path).catalog_acts() == [*ACT_CATALOG.acts, EU_ACT_FILE.act]


def test_index_refuses_two_catalogs_of_all_acts_of_one_source(
    model: EmbeddingModel, db_path: Path
) -> None:
    with pytest.raises(DuplicateCatalogError, match="esbirka"):
        index([OZ_EXCERPT], db_path, model, act_catalogs=[ACT_CATALOG, ACT_CATALOG])

    assert not db_path.exists()


def test_index_without_aliases_keeps_the_stored_ones(model: EmbeddingModel, db_path: Path) -> None:
    index([OZ_EXCERPT], db_path, model, aliases={OZ_ACT.act_id: ["OZ"]})

    index([OZ_EXCERPT], db_path, model)

    assert metadata(db_path).aliases() == {OZ_ACT.act_id: ["OZ"]}


def test_index_registers_the_act_and_version_of_each_file(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])

    index([OZ_EXCERPT, other_act], db_path, model)

    store = metadata(db_path)
    assert store.acts() == [OZ_ACT, OTHER_ACT_FILE.act]
    assert store.versions(OZ_ACT.act_id) == [replace(OZ_ACT_VERSION, retrieved_on="2026-11-29")]
    assert store.versions(OTHER_ACT_FILE.act.act_id) == [OTHER_ACT_FILE.version]


def test_index_registers_the_version_of_a_file_added_to_an_existing_database(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

    index([write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])], db_path, model)

    assert metadata(db_path).acts() == [OZ_ACT, OTHER_ACT_FILE.act]


def test_index_refuses_a_database_without_manifest(model: EmbeddingModel, db_path: Path) -> None:
    create_table_without_manifest(db_path)

    with pytest.raises(IncompatibleDatabaseError, match=r"nemá manifest.*--recreate"):
        index([OZ_EXCERPT], db_path, model)

    assert open_table(db_path).count_rows() == 0


@pytest.mark.parametrize(
    "built_with",
    [
        replace(MANIFEST, schema_version=2),
        replace(MANIFEST, embedding=replace(FAKE_PROFILE, backend="ollama")),
        replace(MANIFEST, embedding=replace(FAKE_PROFILE, model="bge-m3")),
        replace(MANIFEST, embedding=replace(FAKE_PROFILE, revision="2")),
        replace(MANIFEST, embedding=replace(FAKE_PROFILE, dimensions=1024)),
        replace(MANIFEST, embedding=replace(FAKE_PROFILE, document_prefix="passage: ")),
        replace(MANIFEST, analyzer="cs-light-0"),
    ],
    ids=["schema", "backend", "model", "revision", "dimensions", "prefix", "analyzer"],
)
def test_index_refuses_a_database_built_with_another_schema_or_model(
    model: EmbeddingModel, db_path: Path, tmp_path: Path, built_with: Manifest
) -> None:
    index([OZ_EXCERPT], db_path, model)
    metadata(db_path).reset(built_with)

    with pytest.raises(IncompatibleDatabaseError, match="--recreate"):
        index([write_chunks(tmp_path / "new.json", [chunk("1")])], db_path, model)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_index_names_both_models_when_refusing_the_database(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)

    with pytest.raises(IncompatibleDatabaseError) as error:
        index([OZ_EXCERPT], db_path, model_with(model="bge-m3", revision="sha256:bge"))

    message = str(error.value)
    assert f"schéma {SCHEMA_VERSION}, model fake-hash (fake, verze 1), 8 dimenzí" in message
    assert f"schéma {SCHEMA_VERSION}, model bge-m3 (fake, verze sha256:bge), 8 dimenzí" in message


def test_index_names_the_text_analysis_of_a_database_it_refuses(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)
    metadata(db_path).reset(replace(MANIFEST, analyzer="cs-light-0"))

    with pytest.raises(IncompatibleDatabaseError) as error:
        index([OZ_EXCERPT], db_path, model)

    assert "analýza textu cs-light-0" in str(error.value)
    assert f"analýza textu {ANALYZER}" in str(error.value)


def test_index_names_the_schema_of_an_older_database_when_refusing_it(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)
    metadata(db_path).reset(replace(MANIFEST, schema_version=2))

    with pytest.raises(
        IncompatibleDatabaseError, match=rf"schématu 2.*schématem {SCHEMA_VERSION}.*--recreate"
    ):
        index([OZ_EXCERPT], db_path, model)


NOTE_TABLE = create_table_migration("note")


def test_index_builds_a_new_database_in_the_latest_revision(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model, migrations=(NOTE_TABLE,))

    assert SqliteMetadataStore(db_path / "metadata.sqlite").revision() == 1


def test_index_brings_the_metadata_of_an_existing_database_up_to_date(
    model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model, migrations=())

    index([OZ_EXCERPT], db_path, model, migrations=(NOTE_TABLE,))

    store = SqliteMetadataStore(db_path / "metadata.sqlite", migrations=(NOTE_TABLE,))
    assert (store.revision(), store.acts()) == (1, [OZ_ACT])


def test_index_refuses_metadata_written_by_newer_code(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model, migrations=(NOTE_TABLE,))

    with pytest.raises(IncompatibleDatabaseError, match=r"revizi 1.*revizi 0"):
        index([write_chunks(tmp_path / "new.json", [chunk("1")])], db_path, model, migrations=())

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_index_with_recreate_replaces_the_manifest_and_forgets_acts(
    model: EmbeddingModel, db_path: Path, tmp_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)
    other_act = write_chunks_of_other_act(tmp_path / "other.json", [chunk("1")])

    other_model = model_with(model="bge-m3")
    index([other_act], db_path, other_model, recreate=True)

    store = metadata(db_path)
    assert store.manifest() == replace(MANIFEST, embedding=other_model.profile)
    assert store.acts() == [OTHER_ACT_FILE.act]


def test_index_with_recreate_rebuilds_a_database_without_manifest(
    model: EmbeddingModel, db_path: Path
) -> None:
    create_table_without_manifest(db_path)

    index([OZ_EXCERPT], db_path, model, recreate=True)

    assert metadata(db_path).manifest() == MANIFEST
    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)


def test_rerun_after_a_failed_embedding_completes_the_index(
    model: EmbeddingModel, db_path: Path
) -> None:
    with pytest.raises(RuntimeError, match="model spadl"):
        index([OZ_EXCERPT], db_path, broken_model())

    index([OZ_EXCERPT], db_path, model)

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


def test_dry_run_does_not_touch_the_model(
    monkeypatch: pytest.MonkeyPatch, ollama_server: FakeOllamaServer
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--dry-run")

    assert ollama_server.hosts == []


def test_known_defect_dry_run_fails_on_empty_input(chunks_file: Path) -> None:
    write_chunks(chunks_file, [])

    with pytest.raises(ZeroDivisionError):
        dry_run([chunks_file])


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


@pytest.fixture
def index_calls(
    monkeypatch: pytest.MonkeyPatch,
    sentence_transformers: FakeSentenceTransformers,
    ollama_server: FakeOllamaServer,
) -> list[dict[str, Any]]:
    """Argumenty, se kterými CLI zavolalo `index`; model připojuje k falešným backendům."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: calls.append(arguments))
    return calls


def options_of(call: dict[str, Any]) -> dict[str, Any]:
    """Argumenty volání `index` bez připojeného modelu."""
    return {name: value for name, value in call.items() if name != "model"}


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


def test_main_exits_with_status_1_for_missing_catalog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "catalog.json"

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--catalog", str(missing))

    assert exit_info.value.code == 1
    assert f"Chyba: {missing} neexistuje." in capsys.readouterr().err


def test_main_passes_defaults_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]]
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT))

    assert [options_of(call) for call in index_calls] == [
        {
            "chunk_paths": [OZ_EXCERPT],
            "db_path": Path("./law_db"),
            "recreate": False,
            "batch_size": 32,
            "skip_units": {OZ_PARAGRAPH_3080},
            "catalogs": [],
            "allowed_withdrawals": 0,
            "aliases": read_aliases(DEFAULT_ALIASES_FILE),
            "act_catalogs": [],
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
        "--recreate",
        "--batch-size", "8",
        "--skip", "cz/sb/2012/89:paragraf:1", "cz/sb/2012/90:clanek:2",
    )  # fmt: skip

    assert [options_of(call) for call in index_calls] == [
        {
            "chunk_paths": [OZ_EXCERPT, OLD_FORMAT_EXCERPT],
            "db_path": tmp_path / "db",
            "recreate": True,
            "batch_size": 8,
            "skip_units": {
                UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "1"),
                UnitRef("cz/sb/2012/90", UnitKind.ARTICLE, "2"),
            },
            "catalogs": [],
            "allowed_withdrawals": 0,
            "aliases": read_aliases(DEFAULT_ALIASES_FILE),
            "act_catalogs": [],
        }
    ]


def test_main_passes_the_catalog_read_from_its_file_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    catalog = catalog_listing(OTHER_ACT_FILE)
    catalog_path = tmp_path / "catalog.json"
    write_catalog(catalog_path, catalog)

    run_cli(monkeypatch, str(OZ_EXCERPT), "--catalog", str(catalog_path))

    assert [call["catalogs"] for call in index_calls] == [[catalog]]


def test_main_passes_every_given_catalog_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    esbirka = catalog_listing(OTHER_ACT_FILE)
    eurlex = VersionCatalog(source_system="eurlex", versions={})
    write_catalog(tmp_path / "esbirka.json", esbirka)
    write_catalog(tmp_path / "eurlex.json", eurlex)

    run_cli(
        monkeypatch,
        str(OZ_EXCERPT),
        *("--catalog", str(tmp_path / "esbirka.json")),
        *("--catalog", str(tmp_path / "eurlex.json")),
    )

    assert [call["catalogs"] for call in index_calls] == [[esbirka, eurlex]]


def test_main_passes_the_allowed_number_of_withdrawals_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]]
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--allow-withdrawals", "25")

    assert [call["allowed_withdrawals"] for call in index_calls] == [25]


def test_main_passes_the_aliases_read_from_the_given_file_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    aliases_path = tmp_path / "aliases.toml"
    aliases_path.write_text('"cz/sb/2012/89" = ["OZ"]', encoding="utf-8")

    run_cli(monkeypatch, str(OZ_EXCERPT), "--aliases", str(aliases_path))

    assert [call["aliases"] for call in index_calls] == [{"cz/sb/2012/89": ["OZ"]}]


def test_main_passes_the_act_catalog_read_from_its_file_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    acts_path = tmp_path / "acts.json"
    write_act_catalog(acts_path, ACT_CATALOG)

    run_cli(monkeypatch, str(OZ_EXCERPT), "--acts", str(acts_path))

    assert [call["act_catalogs"] for call in index_calls] == [[ACT_CATALOG]]


def test_main_passes_every_given_act_catalog_to_index(
    monkeypatch: pytest.MonkeyPatch, index_calls: list[dict[str, Any]], tmp_path: Path
) -> None:
    eurlex = ActCatalog(source_system="eurlex", acts=[EU_ACT_FILE.act], amendments=[])
    write_act_catalog(tmp_path / "esbirka.json", ACT_CATALOG)
    write_act_catalog(tmp_path / "eurlex.json", eurlex)

    run_cli(
        monkeypatch,
        str(OZ_EXCERPT),
        *("--acts", str(tmp_path / "esbirka.json")),
        *("--acts", str(tmp_path / "eurlex.json")),
    )

    assert [call["act_catalogs"] for call in index_calls] == [[ACT_CATALOG, eurlex]]


def test_main_reports_an_unreadable_act_catalog_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    acts_path = tmp_path / "acts.json"
    acts_path.write_text("{}", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--acts", str(acts_path))

    assert exit_info.value.code == 1
    assert "Chyba: acts.json není katalog aktů" in capsys.readouterr().err
    assert index_calls == []


def test_main_reports_an_invalid_aliases_file_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    aliases_path = tmp_path / "aliases.toml"
    aliases_path.write_text('"cz/sb/2012/89" = "OZ"', encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--aliases", str(aliases_path))

    assert exit_info.value.code == 1
    assert "Chyba: aliases.toml: cz/sb/2012/89" in capsys.readouterr().err
    assert index_calls == []


def test_main_reports_an_unreadable_catalog_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--catalog", str(OZ_EXCERPT))

    assert exit_info.value.code == 1
    assert "Chyba: oz_esbirka_excerpt.json není katalog znění" in capsys.readouterr().err
    assert index_calls == []


def test_main_loads_the_default_model_into_the_process_in_its_measured_revision(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    sentence_transformers.hub["BAAI/bge-m3"] = FakeHubModel(NEWER_BGE_COMMIT, 8192)

    run_cli(monkeypatch, str(OZ_EXCERPT))

    assert index_calls[0]["model"].profile == DEFAULT_PROFILE
    assert sentence_transformers.loaded_revisions == [MEASURED_BGE_COMMIT]


def test_main_loads_the_model_in_the_revision_given_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--revision", NEWER_BGE_COMMIT)

    assert index_calls[0]["model"].profile.revision == NEWER_BGE_COMMIT


def test_main_loads_a_model_that_was_not_measured_in_its_newest_revision(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    run_cli(monkeypatch, str(OZ_EXCERPT), "--model", "intfloat/multilingual-e5-small")

    newest = sentence_transformers.hub["intfloat/multilingual-e5-small"].revision
    assert index_calls[0]["model"].profile.revision == newest


def test_main_connects_the_given_model_at_the_given_host(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    ollama_server: FakeOllamaServer,
) -> None:
    run_cli(
        monkeypatch,
        str(OZ_EXCERPT),
        "--backend", "ollama",
        "--model", "bge-m3",
        "--ollama-host", "http://ollama:11434",
    )  # fmt: skip

    assert index_calls[0]["model"].profile == BGE_PROFILE
    assert ollama_server.hosts == ["http://ollama:11434"]


def test_main_loads_a_model_in_the_process_on_the_given_device(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    run_cli(
        monkeypatch,
        str(OZ_EXCERPT),
        "--backend", "sentence-transformers",
        "--model", "BAAI/bge-m3",
        "--device", "cpu",
    )  # fmt: skip

    assert index_calls[0]["model"].profile.backend == "sentence-transformers"
    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cpu")]


def test_main_exits_with_status_1_when_the_model_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    ollama_server: FakeOllamaServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ollama_server.connection_error = ConnectionError("Connection refused")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--backend", "ollama", "--model", "bge-m3")

    assert exit_info.value.code == 1
    assert "Chyba: Ollama neodpovídá: Connection refused" in capsys.readouterr().err
    assert index_calls == []


def test_main_advises_to_pull_a_model_ollama_does_not_have(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--backend", "ollama", "--model", "mxbai-embed-large")

    assert exit_info.value.code == 1
    assert "ollama pull mxbai-embed-large" in capsys.readouterr().err


def test_main_rejects_an_unknown_backend(
    monkeypatch: pytest.MonkeyPatch,
    index_calls: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--backend", "faiss")

    assert exit_info.value.code == 2
    assert index_calls == []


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
    sentence_transformers: FakeSentenceTransformers,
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
    sentence_transformers: FakeSentenceTransformers,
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


def test_main_reports_an_implausible_catalog_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    sentence_transformers: FakeSentenceTransformers,
    db_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    empty_catalog = tmp_path / "catalog.json"
    write_catalog(empty_catalog, VersionCatalog(source_system="esbirka", versions={}))

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(OZ_EXCERPT), "--db", str(db_path), "--catalog", str(empty_catalog))

    assert exit_info.value.code == 1
    assert "Chyba: Katalog zdroje esbirka nevede žádné znění." in capsys.readouterr().err


def test_main_reports_two_catalogs_of_one_source_and_exits_with_status_1(
    monkeypatch: pytest.MonkeyPatch,
    sentence_transformers: FakeSentenceTransformers,
    db_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    catalog = tmp_path / "catalog.json"
    write_catalog(catalog, catalog_listing(OTHER_ACT_FILE))

    with pytest.raises(SystemExit) as exit_info:
        run_cli(
            monkeypatch,
            *(str(OZ_EXCERPT), "--db", str(db_path)),
            *("--catalog", str(catalog), "--catalog", str(catalog)),
        )

    assert exit_info.value.code == 1
    assert "Chyba: Víc katalogů téhož zdroje: esbirka." in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Indexování po souborech
# ---------------------------------------------------------------------------


class _RecordingEncoder(FakeEncoder):
    """Falešný encoder, který zapíše každou dávku do společného záznamu událostí."""

    def __init__(self, events: list[str]) -> None:
        super().__init__()
        self._events = events

    def encode(self, texts: Sequence[str]) -> Encoding:
        self._events.extend(f"embed {text}" for text in texts)
        return super().encode(texts)


def test_index_reads_the_chunks_of_a_version_again_only_when_it_writes_it(
    tmp_path: Path, db_path: Path
) -> None:
    first = write_chunks(tmp_path / "first.json", [chunk("1", "první")])
    second = write_chunks_of_other_act(tmp_path / "second.json", [chunk("2", "druhý")])
    events: list[str] = []

    def reading(path: Path) -> ChunkFile:
        events.append(f"read {path.name}")
        return read_chunk_file(path)

    model = EmbeddingModel(
        profile=FAKE_PROFILE, embedder=PrefixingEmbedder(_RecordingEncoder(events))
    )
    index([first, second], db_path, model, read=reading)

    assert events == [
        "read first.json",
        "read second.json",
        "read first.json",
        "embed první",
        "read second.json",
        "embed druhý",
    ]


def test_index_writes_no_version_when_a_later_file_is_invalid(
    tmp_path: Path, model: EmbeddingModel, db_path: Path
) -> None:
    index([OZ_EXCERPT], db_path, model)
    changed = write_chunks_of_other_act(tmp_path / "other.json", [chunk("1", "nové znění")])

    with pytest.raises(ChunkFileError):
        index([changed, OLD_FORMAT_EXCERPT], db_path, model)

    assert sorted(stored_rows(db_path)) == sorted(OZ_EXCERPT_IDS)
    assert [act.act_id for act in metadata(db_path).acts()] == [OZ_ACT.act_id]
