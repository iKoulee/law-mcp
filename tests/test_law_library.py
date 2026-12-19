"""Testy čtecí strany databáze: akty, ustanovení, členění, hledání a změny mezi zněními.

Metadata jsou skutečné SQLite, chunky skutečná LanceDB v `tmp_path`, model falešný.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import lancedb
import pytest

from act_catalog import ActCatalog
from act_lookup import UnknownActError
from chunk_table import ChunkTable
from conftest import FAKE_DIMENSIONS, FAKE_PROFILE, OZ_ACT, OZ_ACT_VERSION, chunk_row
from embedding import EmbeddingModel
from fulltext_analysis import ANALYZER
from indexer import TABLE_NAME, make_schema
from law_library import (
    ActOnDay,
    ActOutsideDatabaseError,
    FoundActs,
    HistoryEntry,
    LawLibrary,
    LinkedReference,
    NoEffectiveVersionError,
    Overview,
    ReferenceDirection,
)
from law_model import (
    SCHEMA_VERSION,
    Act,
    Amendment,
    ApplicationDay,
    ApplicationKind,
    Correction,
    Division,
    Manifest,
    OutlineEntry,
    Reference,
    ReferenceKind,
    Repeal,
    UnitChange,
    UnitChangeKind,
    UnitKind,
)
from law_search import VectorSearch
from metadata_migrations import MIGRATIONS, REFERENCE_REVISION, UNIT_HISTORY_REVISION
from metadata_store import OutdatedMetadataError, SqliteMetadataStore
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

# Novela občanského zákoníku: katalog ji zná, databáze její text nemá.
AMENDING_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2026/270",
    source_key="sb/2026/270",
    source_iri="https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2026/270",
    year=2026,
    number="270",
    citation="270/2026 Sb.",
    title="Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník",
)


def catalog_of(
    acts: list[Act],
    amendments: list[Amendment],
    repeals: Sequence[Repeal] = (),
    unit_changes: Sequence[UnitChange] = (),
) -> ActCatalog:
    return ActCatalog(
        source_system="esbirka",
        acts=acts,
        amendments=amendments,
        repeals=list(repeals),
        unit_changes=list(unit_changes),
    )


def oz_change(number: str, day: str, kind: UnitChangeKind = UnitChangeKind.AMENDED) -> UnitChange:
    return UnitChange(OZ_ACT.act_id, UnitKind.PARAGRAPH, number, day, AMENDING_ACT.act_id, kind)


MANIFEST = Manifest(schema_version=SCHEMA_VERSION, embedding=FAKE_PROFILE, analyzer=ANALYZER)


@pytest.fixture
def store(tmp_path: Path) -> SqliteMetadataStore:
    store = SqliteMetadataStore(tmp_path / "metadata.sqlite")
    store.reset(MANIFEST)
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
    assert library.find_acts("89/2012 Sb.", DAY_2027).in_database == [ActOnDay(OZ_ACT, OZ_2027)]


def test_find_acts_gives_an_act_without_effective_version_too(library: LawLibrary) -> None:
    found = library.find_acts("občanský zákoník", date(2020, 1, 1))

    assert found.in_database == [ActOnDay(OZ_ACT, None)]


def test_find_acts_gives_acts_of_the_catalog_outside_the_database_apart(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], []))

    found = library.find_acts("občanský zákoník", DAY_2026)

    assert found == FoundActs(in_database=[ActOnDay(OZ_ACT, OZ_2026)], outside=[AMENDING_ACT])


def test_find_acts_gives_the_repeal_days_of_the_acts_it_found(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    unrelated = replace(AMENDING_ACT, act_id="cz/sb/1921/14", citation="14/1921 Sb.", title="")
    repeals = [Repeal(OZ_ACT.act_id, "2030-01-01"), Repeal(unrelated.act_id, "1953-01-01")]
    store.replace_act_catalog(catalog_of([OZ_ACT, unrelated], [], repeals))

    found = library.find_acts("89/2012 Sb.", DAY_2026)

    assert found.repealed == {OZ_ACT.act_id: "2030-01-01"}


def test_find_acts_never_gives_an_act_of_the_database_as_outside_it(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    # Znění z SPARQL nese prázdný název, takže akt podle slov najde jen katalog.
    store.register(replace(OZ_ACT, title=""), OZ_2026)
    store.replace_act_catalog(catalog_of([OZ_ACT], []))

    found = library.find_acts("občanský zákoník", DAY_2026)

    assert found.outside == []


def test_find_acts_finds_an_act_of_the_database_by_the_title_the_catalog_knows(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    untitled = replace(OZ_ACT, title="")
    store.register(untitled, OZ_2026)
    store.replace_act_catalog(catalog_of([OZ_ACT], []))

    found = library.find_acts("občanský zákoník", DAY_2026)

    assert found.in_database == [ActOnDay(untitled, OZ_2026)]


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


def test_provision_of_a_nested_point_gives_the_point_it_lies_in(
    library: LawLibrary, lance_table: Any
) -> None:
    lance_table.add(
        [chunk_row("p", OZ_2026.version_id, unit="bod", number="1.1.3", label="Bod 1.1.3")]
    )

    provision = library.provision("89/2012 Sb.", "bod 1.1.3.6", DAY_2026)

    assert [row["id"] for row in provision.rows] == ["p"]


def test_provision_of_an_unknown_act_raises(library: LawLibrary) -> None:
    with pytest.raises(UnknownActError):
        library.provision("1/2099 Sb.", "§ 5", DAY_2026)


def test_provision_of_an_act_outside_the_database_names_the_acts_it_amends(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    amendment = Amendment(AMENDING_ACT.act_id, OZ_ACT.act_id, effective_from="2027-01-01")
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], [amendment]))

    with pytest.raises(ActOutsideDatabaseError) as error:
        library.provision("270/2026 Sb.", "§ 1", DAY_2027)

    assert (error.value.act, error.value.amended) == (AMENDING_ACT, [OZ_ACT])


def test_provision_of_a_repealed_act_outside_the_database_names_its_repeal(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    repeal = Repeal(AMENDING_ACT.act_id, "2027-01-01")
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], [], [repeal]))

    with pytest.raises(ActOutsideDatabaseError) as error:
        library.provision("270/2026 Sb.", "§ 1", DAY_2027)

    assert error.value.repealed_on == "2027-01-01"


def test_provision_of_an_act_without_effective_version_raises(library: LawLibrary) -> None:
    with pytest.raises(NoEffectiveVersionError) as error:
        library.provision("89/2012 Sb.", "§ 5", date(2020, 1, 1))

    assert error.value.versions == [OZ_2026, OZ_2027]


def test_provision_of_a_repealed_act_without_effective_version_names_its_repeal(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.replace_act_catalog(catalog_of([OZ_ACT], [], [Repeal(OZ_ACT.act_id, "2027-01-01")]))

    with pytest.raises(NoEffectiveVersionError) as error:
        library.provision("89/2012 Sb.", "§ 5", date(2020, 1, 1))

    assert error.value.repealed_on == "2027-01-01"


def test_provision_names_the_last_change_of_the_unit_in_its_version(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    lance_table.add([chunk_row("a", OZ_2026.version_id, number="5", label="§ 5")])
    changes = [
        oz_change("5", "2018-07-01"),
        oz_change("5", "2026-01-01"),
        oz_change("5", "2027-01-01"),
    ]
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], [], unit_changes=changes))

    provision = library.provision("89/2012 Sb.", "§ 5", DAY_2026)

    assert provision.last_change == HistoryEntry(oz_change("5", "2026-01-01"), AMENDING_ACT)


def test_provision_without_a_known_change_names_none(library: LawLibrary, lance_table: Any) -> None:
    lance_table.add([chunk_row("a", OZ_2026.version_id, number="5", label="§ 5")])

    assert library.provision("89/2012 Sb.", "§ 5", DAY_2026).last_change is None


def test_provision_history_gives_the_changes_of_the_unit_newest_first(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    changes = [
        oz_change("5", "2018-07-01", UnitChangeKind.INSERTED),
        oz_change("5", "2026-01-01"),
        oz_change("6", "2026-01-01"),
    ]
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], [], unit_changes=changes))

    history = library.provision_history("89/2012 Sb.", "§ 5")

    assert history.act == OZ_ACT
    assert history.changes == [
        HistoryEntry(oz_change("5", "2026-01-01"), AMENDING_ACT),
        HistoryEntry(oz_change("5", "2018-07-01", UnitChangeKind.INSERTED), AMENDING_ACT),
    ]


def test_provision_history_of_an_amendment_the_catalog_lacks_names_no_act(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.replace_act_catalog(catalog_of([OZ_ACT], [], unit_changes=[oz_change("5", "2026-01-01")]))

    history = library.provision_history("89/2012 Sb.", "§ 5")

    assert history.changes == [HistoryEntry(oz_change("5", "2026-01-01"), None)]


def test_provision_history_over_metadata_without_unit_changes_raises(
    tmp_path: Path, lance_table: Any, model: EmbeddingModel
) -> None:
    older = SqliteMetadataStore(
        tmp_path / "older.sqlite", migrations=MIGRATIONS[: UNIT_HISTORY_REVISION - 1]
    )
    older.reset(MANIFEST)
    older.register(OZ_ACT, OZ_2026)
    library = LawLibrary(
        catalog=SqliteMetadataStore(tmp_path / "older.sqlite"),
        chunks=ChunkTable(lance_table),
        search=VectorSearch(lance_table, lambda: model.embedder),
    )

    with pytest.raises(OutdatedMetadataError):
        library.provision_history("89/2012 Sb.", "§ 5")


def oz_reference(number: str, target_act: Act, target_number: str | None) -> Reference:
    return Reference(
        unit=UnitKind.PARAGRAPH,
        number=number,
        target_act_id=target_act.act_id,
        target_unit=UnitKind.PARAGRAPH if target_number else None,
        target_number=target_number,
        kind=ReferenceKind.REFERENCE,
        citation="citace",
    )


def test_references_from_a_unit_are_those_of_the_version_effective_on_the_day(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    to_amendment = oz_reference("5", AMENDING_ACT, "1")
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], []))
    store.register(OZ_ACT, OZ_2026, references=(to_amendment, oz_reference("6", OZ_ACT, "1")))
    store.register(OZ_ACT, OZ_2027, references=(oz_reference("5", OZ_ACT, "2"),))

    found = library.references("89/2012 Sb.", "§ 5", DAY_2026, ReferenceDirection.OUTGOING)

    assert (found.act, found.version) == (OZ_ACT, OZ_2026)
    assert found.references == [LinkedReference(to_amendment, AMENDING_ACT)]


# Zákon v databázi, který odkazuje na občanský zákoník.
CONSUMER_ACT = replace(
    AMENDING_ACT,
    act_id="cz/sb/1992/634",
    source_key="sb/1992/634",
    year=1992,
    number="634",
    citation="634/1992 Sb.",
    title="Zákon o ochraně spotřebitele",
)
CONSUMER_2026 = replace(OZ_2026, version_id="cz/sb/1992/634/2026-01-01", act_id=CONSUMER_ACT.act_id)
CONSUMER_2027 = replace(OZ_2027, version_id="cz/sb/1992/634/2027-01-01", act_id=CONSUMER_ACT.act_id)


def test_references_to_a_unit_come_from_the_versions_effective_on_the_day(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    to_section_5 = oz_reference("3", OZ_ACT, "5")
    store.register(CONSUMER_ACT, CONSUMER_2026, references=(to_section_5,))
    store.register(CONSUMER_ACT, CONSUMER_2027, references=(oz_reference("4", OZ_ACT, "5"),))
    store.register(OZ_ACT, OZ_2026, references=(oz_reference("6", OZ_ACT, "5"),))

    found = library.references("89/2012 Sb.", "§ 5", DAY_2026, ReferenceDirection.INCOMING)

    assert found.references == [
        LinkedReference(to_section_5, CONSUMER_ACT),
        LinkedReference(oz_reference("6", OZ_ACT, "5"), OZ_ACT),
    ]


def test_references_to_a_unit_leave_out_the_promulgated_text_of_a_consolidated_act(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.register(OZ_ACT, OZ_PROMULGATED, references=(oz_reference("6", OZ_ACT, "5"),))

    found = library.references("89/2012 Sb.", "§ 5", DAY_2026, ReferenceDirection.INCOMING)

    assert found.references == []


def test_references_to_an_act_without_a_unit_are_those_naming_the_act_as_a_whole(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    to_act = oz_reference("3", OZ_ACT, None)
    store.register(CONSUMER_ACT, CONSUMER_2026, references=(to_act, oz_reference("4", OZ_ACT, "5")))

    found = library.references("89/2012 Sb.", "", DAY_2026, ReferenceDirection.INCOMING)

    assert (found.unit, found.references) == (None, [LinkedReference(to_act, CONSUMER_ACT)])


def test_references_to_an_act_outside_the_database_name_the_act_from_the_catalog(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], []))
    to_amendment = oz_reference("5", AMENDING_ACT, None)
    store.register(OZ_ACT, OZ_2026, references=(to_amendment,))

    found = library.references("270/2026 Sb.", "", DAY_2026, ReferenceDirection.INCOMING)

    assert (found.act, found.references) == (
        AMENDING_ACT,
        [LinkedReference(to_amendment, OZ_ACT)],
    )


def test_references_over_metadata_without_references_raise(
    tmp_path: Path, lance_table: Any, model: EmbeddingModel
) -> None:
    older = SqliteMetadataStore(
        tmp_path / "older.sqlite", migrations=MIGRATIONS[: REFERENCE_REVISION - 1]
    )
    older.reset(MANIFEST)
    older.register(OZ_ACT, OZ_2026)
    library = LawLibrary(
        catalog=SqliteMetadataStore(tmp_path / "older.sqlite"),
        chunks=ChunkTable(lance_table),
        search=VectorSearch(lance_table, lambda: model.embedder),
    )

    with pytest.raises(OutdatedMetadataError):
        library.references("89/2012 Sb.", "§ 5", DAY_2026, ReferenceDirection.OUTGOING)


def test_provision_counts_the_references_from_and_to_the_unit(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    lance_table.add([chunk_row("a", OZ_2026.version_id, number="5", label="§ 5")])
    store.register(
        OZ_ACT, OZ_2026, references=(oz_reference("5", OZ_ACT, "1"), oz_reference("5", OZ_ACT, "2"))
    )
    store.register(CONSUMER_ACT, CONSUMER_2026, references=(oz_reference("3", OZ_ACT, "5"),))

    provision = library.provision("89/2012 Sb.", "§ 5", DAY_2026)

    assert (provision.outgoing_references, provision.incoming_references) == (2, 1)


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


EIDAS_ACT = replace(
    OZ_ACT,
    act_id="eu/reg/2014/910",
    source_system="eurlex",
    source_key="32014R0910",
    jurisdiction="eu",
    collection=None,
    year=2014,
    number="910",
    citation="nařízení (EU) č. 910/2014",
)
EIDAS_2024 = replace(
    OZ_ACT_VERSION,
    act_id=EIDAS_ACT.act_id,
    version_id="eu/reg/2014/910/2024-10-18",
    valid_from="2024-10-18",
    valid_to=None,
)


def test_search_names_the_sources_of_its_hits_once_each(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    store.register(EIDAS_ACT, EIDAS_2024)
    eidas = {"act_id": EIDAS_ACT.act_id, "valid_from": "2024-10-18"}
    lance_table.add(
        [
            chunk_row("oz", text="podpis"),
            chunk_row("eidas-1", EIDAS_2024.version_id, text="podpis", **eidas),
            chunk_row("eidas-2", EIDAS_2024.version_id, text="podpis", **eidas),
        ]
    )

    result = library.search("podpis", DAY_2026, limit=5)

    assert sorted(result.source_systems) == ["esbirka", "eurlex"]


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


def test_act_changes_name_the_amendments_that_took_effect_with_each_version(
    library: LawLibrary, store: SqliteMetadataStore
) -> None:
    other_amendment = Amendment(AMENDING_ACT.act_id, OZ_ACT.act_id, effective_from="2028-01-01")
    store.replace_act_catalog(
        catalog_of(
            [OZ_ACT, AMENDING_ACT],
            [Amendment(AMENDING_ACT.act_id, OZ_ACT.act_id, "2027-01-01"), other_amendment],
        )
    )

    changes = library.act_changes("89/2012 Sb.", since=DAY_2026, until=DAY_2027)

    assert changes.amendments == {OZ_2027.version_id: [AMENDING_ACT]}


def test_act_changes_name_the_amendments_of_each_changed_unit(
    library: LawLibrary, store: SqliteMetadataStore, lance_table: Any
) -> None:
    lance_table.add(
        [
            chunk_row("2", OZ_2026.version_id, label="§ 2", number="2", content_hash="b"),
            chunk_row("2'", OZ_2027.version_id, label="§ 2", number="2", content_hash="B"),
            chunk_row("3'", OZ_2027.version_id, label="§ 3", number="3", content_hash="c"),
        ]
    )
    changes = [
        oz_change("2", "2026-01-01"),
        oz_change("2", "2027-01-01"),
        oz_change("3", "2027-01-01"),
    ]
    store.replace_act_catalog(catalog_of([OZ_ACT, AMENDING_ACT], [], unit_changes=changes))

    changes_between = library.act_changes("89/2012 Sb.", since=DAY_2026, until=DAY_2027)

    assert changes_between.unit_amendments == {"§ 2": [AMENDING_ACT], "§ 3": [AMENDING_ACT]}


def test_act_changes_without_the_old_version_compare_no_units(library: LawLibrary) -> None:
    changes = library.act_changes("89/2012 Sb.", since=date(2020, 1, 1), until=DAY_2027)

    assert (changes.old, changes.new) == (None, OZ_2027)
    assert changes.versions == [OZ_2026, OZ_2027]
    assert changes.units is None


def test_new_versions_lists_versions_of_every_act_starting_in_the_range(
    library: LawLibrary,
) -> None:
    assert library.new_versions(since=DAY_2026, until=DAY_2027) == [ActOnDay(OZ_ACT, OZ_2027)]


def test_overview_counts_acts_and_versions_and_gives_the_data_date_of_each_source(
    library: LawLibrary,
) -> None:
    assert library.overview() == Overview(
        acts=1, versions=2, data_dates={"esbirka": OZ_ACT_VERSION.retrieved_on}
    )


def test_data_dates_give_the_day_each_source_is_up_to_date_on(library: LawLibrary) -> None:
    assert library.data_dates() == {"esbirka": OZ_ACT_VERSION.retrieved_on}


AI_ACT = replace(
    EIDAS_ACT,
    act_id="eu/reg/2024/1689",
    source_key="32024R1689",
    year=2024,
    number="1689",
    citation="nařízení (EU) 2024/1689",
)
AI_ACT_OJ = replace(
    OZ_ACT_VERSION,
    act_id=AI_ACT.act_id,
    version_id="eu/reg/2024/1689/oj",
    valid_from="2024-08-01",
    valid_to="2026-07-26",
    is_promulgated=True,
)
AI_ACT_2026 = replace(
    OZ_ACT_VERSION,
    act_id=AI_ACT.act_id,
    version_id="eu/reg/2024/1689/2026-07-27",
    valid_from="2026-07-27",
    valid_to=None,
)
AI_ACT_CORRECTION = Correction(
    AI_ACT.act_id,
    "2026-03-27",
    "32024R1689R(03)",
    "http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj",
)
AI_ACT_APPLICATION = [
    ApplicationDay(AI_ACT.act_id, "2025-02-02", ApplicationKind.PART, "čl. 113 písm. a)"),
    ApplicationDay(AI_ACT.act_id, "2026-08-02", ApplicationKind.ACT, "čl. 113"),
]
DAY_AFTER_CONSOLIDATION = date(2026, 9, 1)


@pytest.fixture
def ai_act_library(library: LawLibrary, store: SqliteMetadataStore, lance_table: Any) -> LawLibrary:
    """Knihovna s AI Actem: text v Úředním věstníku, konsolidované znění, oprava a dny použití."""
    for version in (AI_ACT_OJ, AI_ACT_2026):
        store.register(AI_ACT, version)
        lance_table.add(
            [
                chunk_row(
                    f"{version.version_id}/art_5",
                    version.version_id,
                    act_id=AI_ACT.act_id,
                    unit="clanek",
                    number="5",
                    label="Čl. 5",
                    valid_from=version.valid_from,
                    valid_to=version.valid_to,
                )
            ]
        )
    store.replace_act_catalog(
        ActCatalog(
            "eurlex",
            acts=[AI_ACT],
            amendments=[],
            corrections=[AI_ACT_CORRECTION],
            application_days=AI_ACT_APPLICATION,
        )
    )
    return library


def test_provision_of_an_act_gives_its_application_days(ai_act_library: LawLibrary) -> None:
    provision = ai_act_library.provision("2024/1689", "čl. 5", DAY_AFTER_CONSOLIDATION)

    assert provision.application_days == AI_ACT_APPLICATION


def test_provision_from_the_promulgated_text_names_the_corrections_it_lacks(
    ai_act_library: LawLibrary,
) -> None:
    provision = ai_act_library.provision("2024/1689", "čl. 5", DAY_2026)

    assert provision.version == AI_ACT_OJ
    assert provision.missing_corrections == [AI_ACT_CORRECTION]


def test_provision_from_a_consolidated_version_lacks_no_correction(
    ai_act_library: LawLibrary,
) -> None:
    provision = ai_act_library.provision("2024/1689", "čl. 5", DAY_AFTER_CONSOLIDATION)

    assert provision.missing_corrections == []


def test_structure_of_an_act_gives_its_application_days(ai_act_library: LawLibrary) -> None:
    structure = ai_act_library.structure("2024/1689", DAY_AFTER_CONSOLIDATION)

    assert structure.application_days == AI_ACT_APPLICATION


@pytest.mark.parametrize(
    ("since", "expected"),
    [(date(2026, 3, 26), [AI_ACT_CORRECTION]), (date(2026, 3, 27), [])],
    ids=["published after the first day", "published on the first day"],
)
def test_act_changes_name_the_corrections_published_after_the_first_day(
    ai_act_library: LawLibrary, since: date, expected: list[Correction]
) -> None:
    changes = ai_act_library.act_changes("2024/1689", since=since, until=DAY_AFTER_CONSOLIDATION)

    assert changes.corrections == expected
