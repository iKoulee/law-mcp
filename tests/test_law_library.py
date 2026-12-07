"""Testy čtecí strany databáze: akty, ustanovení, členění, hledání a změny mezi zněními.

Metadata jsou skutečné SQLite, chunky skutečná LanceDB v `tmp_path`, model falešný.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import lancedb
import pytest

from act_lookup import UnknownActError
from chunk_table import ChunkTable
from conftest import FAKE_DIMENSIONS, FAKE_PROFILE, OZ_ACT, OZ_ACT_VERSION, chunk_row
from embedding import EmbeddingModel
from fulltext_analysis import ANALYZER
from indexer import TABLE_NAME, make_schema
from law_library import ActOnDay, LawLibrary, NoEffectiveVersionError, Overview
from law_model import SCHEMA_VERSION, Division, Manifest, OutlineEntry
from law_search import VectorSearch
from metadata_store import SqliteMetadataStore
from version_changes import UnitChanges

DAY_2026 = date(2026, 6, 1)
DAY_2027 = date(2027, 6, 1)
OZ_2026 = OZ_ACT_VERSION  # účinné 2026-01-01 až 2026-12-31
OZ_2027 = replace(
    OZ_ACT_VERSION, version_id="cz/sb/2012/89/2027-01-01", valid_from="2027-01-01", valid_to=None
)
# Vyhlášený text nemá konec platnosti, takže ke dni platí vedle konsolidovaného znění.
OZ_PROMULGATED = replace(
    OZ_ACT_VERSION,
    version_id="cz/sb/2012/89/0000-00-00",
    valid_from="2012-03-22",
    valid_to=None,
    is_promulgated=True,
)


@pytest.fixture
def store(tmp_path: Path) -> SqliteMetadataStore:
    store = SqliteMetadataStore(tmp_path / "metadata.sqlite")
    store.reset(Manifest(schema_version=SCHEMA_VERSION, embedding=FAKE_PROFILE, analyzer=ANALYZER))
    store.register(OZ_ACT, OZ_2026)
    store.register(OZ_ACT, OZ_2027)
    return store


@pytest.fixture
def lance_table(tmp_path: Path) -> Any:
    database = lancedb.connect(str(tmp_path / "db"))
    return database.create_table(TABLE_NAME, schema=make_schema(FAKE_DIMENSIONS))


@pytest.fixture
def library(store: SqliteMetadataStore, lance_table: Any, model: EmbeddingModel) -> LawLibrary:
    return LawLibrary(
        catalog=store,
        chunks=ChunkTable(lance_table),
        search=VectorSearch(lance_table, lambda: model.embedder),
    )


def test_find_acts_gives_each_act_with_its_version_effective_on_the_day(
    library: LawLibrary,
) -> None:
    assert library.find_acts("89/2012 Sb.", DAY_2027) == [ActOnDay(OZ_ACT, OZ_2027)]


def test_find_acts_gives_an_act_without_effective_version_too(library: LawLibrary) -> None:
    assert library.find_acts("občanský zákoník", date(2020, 1, 1)) == [ActOnDay(OZ_ACT, None)]


def test_provision_gives_every_part_of_the_unit_in_the_effective_version(
    library: LawLibrary, lance_table: Any
) -> None:
    lance_table.add(
        [
            chunk_row("a#1", OZ_2026.version_id, number="5", label="§ 5", part=1, ordinal=1),
            chunk_row("a#2", OZ_2026.version_id, number="5", label="§ 5", part=2, ordinal=2),
            chunk_row("b", OZ_2027.version_id, number="5", label="§ 5"),
        ]
    )

    provision = library.provision("89/2012 Sb.", "§ 5", DAY_2026)

    assert (provision.act, provision.version) == (OZ_ACT, OZ_2026)
    assert [row["id"] for row in provision.rows] == ["a#1", "a#2"]


def test_provision_of_an_unknown_act_raises(library: LawLibrary) -> None:
    with pytest.raises(UnknownActError):
        library.provision("1/2099 Sb.", "§ 5", DAY_2026)


def test_provision_of_an_act_without_effective_version_raises(library: LawLibrary) -> None:
    with pytest.raises(NoEffectiveVersionError) as error:
        library.provision("89/2012 Sb.", "§ 5", date(2020, 1, 1))

    assert error.value.versions == [OZ_2026, OZ_2027]


PART_FOUR = Division("/dokument/norma/cast_4", "ČÁST ČTVRTÁ", "RELATIVNÍ MAJETKOVÁ PRÁVA")
TITLE_ONE = Division("/dokument/norma/cast_4/hlava_1", "HLAVA I", "Všeobecná ustanovení")
TITLE_TWO = Division("/dokument/norma/cast_4/hlava_2", "HLAVA II", "Závazky z právních jednání")
PURCHASE = Division("/dokument/norma/cast_4/hlava_2/dil_1", "Díl 1", "Koupě")
OUTLINE = [
    OutlineEntry(PART_FOUR, 1, "§ 1721", "§ 3014", 1290),
    OutlineEntry(TITLE_ONE, 2, "§ 1721", "§ 1990", 270),
    OutlineEntry(TITLE_TWO, 2, "§ 1991", "§ 3014", 1020),
    OutlineEntry(PURCHASE, 3, "§ 2079", "§ 2183", 105),
]


def test_structure_gives_the_outline_of_the_effective_version(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.register(OZ_ACT, OZ_2026, OUTLINE)

    structure = library.structure("89/2012 Sb.", DAY_2026)

    assert (structure.act, structure.version, structure.entries) == (OZ_ACT, OZ_2026, OUTLINE)


def test_structure_narrowed_by_a_heading_keeps_the_ancestors_of_what_matches(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.register(OZ_ACT, OZ_2026, OUTLINE)

    structure = library.structure("89/2012 Sb.", DAY_2026, heading="koupi")

    assert [entry.division for entry in structure.entries] == [PART_FOUR, TITLE_TWO, PURCHASE]


def test_search_in_an_act_finds_only_its_effective_version(
    library: LawLibrary, lance_table: Any
) -> None:
    lance_table.add(
        [
            chunk_row("2026", OZ_2026.version_id, text="koupě"),
            chunk_row("2027", OZ_2027.version_id, text="koupě", valid_from="2027-01-01"),
            chunk_row("other", text="koupě", act_id="cz/sb/2012/90"),
        ]
    )

    result = library.search("koupě", DAY_2026, limit=5, act_reference="89/2012 Sb.")

    assert result.act == OZ_ACT
    assert [hit.row["id"] for hit in result.hits] == ["2026"]


def test_search_in_an_act_leaves_out_the_promulgated_text_of_a_consolidated_act(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    store.register(OZ_ACT, OZ_PROMULGATED)
    lance_table.add(
        [
            chunk_row(
                "promulgated", OZ_PROMULGATED.version_id, text="koupě", valid_from="2012-03-22"
            ),
            chunk_row("2026", OZ_2026.version_id, text="koupě"),
        ]
    )

    result = library.search("koupě", DAY_2026, limit=5, act_reference="89/2012 Sb.")

    assert [hit.row["id"] for hit in result.hits] == ["2026"]


def test_search_without_an_act_leaves_out_the_promulgated_text_of_a_consolidated_act(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    store.register(OZ_ACT, OZ_PROMULGATED)
    lance_table.add(
        [
            chunk_row(
                "promulgated", OZ_PROMULGATED.version_id, text="koupě", valid_from="2012-03-22"
            ),
            chunk_row("2026", OZ_2026.version_id, text="koupě"),
        ]
    )

    result = library.search("koupě", DAY_2026, limit=5)

    assert [hit.row["id"] for hit in result.hits] == ["2026"]


def test_search_without_an_act_searches_every_act(library: LawLibrary, lance_table: Any) -> None:
    lance_table.add(
        [chunk_row("oz", text="koupě"), chunk_row("zok", text="koupě", act_id="cz/sb/2012/90")]
    )

    result = library.search("koupě", DAY_2026, limit=5)

    assert result.act is None
    assert sorted(hit.row["id"] for hit in result.hits) == ["oz", "zok"]


def test_act_changes_compare_the_versions_effective_on_both_days(
    library: LawLibrary, lance_table: Any
) -> None:
    lance_table.add(
        [
            chunk_row("1", OZ_2026.version_id, label="§ 1", content_hash="a", ordinal=1),
            chunk_row("2", OZ_2026.version_id, label="§ 2", content_hash="b", ordinal=2),
            chunk_row("1'", OZ_2027.version_id, label="§ 1", content_hash="a", ordinal=1),
            chunk_row("2'", OZ_2027.version_id, label="§ 2", content_hash="B", ordinal=2),
        ]
    )

    changes = library.act_changes("89/2012 Sb.", since=DAY_2026, until=DAY_2027)

    assert (changes.old, changes.new) == (OZ_2026, OZ_2027)
    assert changes.versions == [OZ_2027]
    assert changes.units == UnitChanges(added=[], removed=[], changed=["§ 2"])


def test_act_changes_without_the_old_version_compare_no_units(library: LawLibrary) -> None:
    changes = library.act_changes("89/2012 Sb.", since=date(2020, 1, 1), until=DAY_2027)

    assert (changes.old, changes.new) == (None, OZ_2027)
    assert changes.versions == [OZ_2026, OZ_2027]
    assert changes.units is None


def test_new_versions_lists_versions_of_every_act_starting_in_the_range(
    library: LawLibrary,
) -> None:
    assert library.new_versions(since=DAY_2026, until=DAY_2027) == [ActOnDay(OZ_ACT, OZ_2027)]


def test_overview_counts_acts_and_versions_and_gives_the_data_date(library: LawLibrary) -> None:
    assert library.overview() == Overview(acts=1, versions=2, data_date=OZ_ACT_VERSION.retrieved_on)
