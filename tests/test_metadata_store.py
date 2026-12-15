"""Testy úložiště metadat: manifest databáze, akty a jejich znění ve skutečném SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from act_catalog import ActCatalog
from conftest import OZ_ACT, OZ_ACT_VERSION, create_table_migration, table_names
from embedding import EmbeddingProfile
from law_model import (
    SCHEMA_VERSION,
    Act,
    ActVersion,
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
    VersionReference,
)
from metadata_migrations import (
    MIGRATIONS,
    REFERENCE_REVISION,
    REPEAL_REVISION,
    UNIT_HISTORY_REVISION,
)
from metadata_store import (
    MissingManifestError,
    OutdatedManifestError,
    OutdatedMetadataError,
    SqliteMetadataStore,
)

E5_PROFILE = EmbeddingProfile(
    backend="sentence-transformers",
    model="intfloat/multilingual-e5-large",
    revision="0dc5580a448e4284468b8909bae50fa925907bc5",
    dimensions=1024,
    context_tokens=512,
    query_prefix="query: ",
    document_prefix="passage: ",
)
MANIFEST = Manifest(schema_version=SCHEMA_VERSION, embedding=E5_PROFILE, analyzer="cs-light-1")
# Manifest, jak ho zapisovalo schéma 2: bez backendu, revize, kontextu a prefixů.
SCHEMA_2_MANIFEST = """
    CREATE TABLE manifest (
        id                   INTEGER PRIMARY KEY CHECK (id = 1),
        schema_version       INTEGER NOT NULL,
        embedding_model      TEXT    NOT NULL,
        embedding_dimensions INTEGER NOT NULL
    ) STRICT;
    INSERT INTO manifest VALUES (1, 2, 'nomic-embed-text', 768);
"""
OZ_VERSION_2027 = replace(
    OZ_ACT_VERSION,
    version_id="cz/sb/2012/89/2027-01-01",
    valid_from="2027-01-01",
    valid_to=None,
    retrieved_on="2026-12-15",
)
EIDAS = Act(
    act_id="eu/32014R0910",
    source_system="eurlex",
    source_key="32014R0910",
    source_iri="http://data.europa.eu/eli/reg/2014/910/oj",
    jurisdiction="eu",
    collection=None,
    year=2014,
    number="910",
    citation="nařízení (EU) č. 910/2014",
    title="Nařízení o elektronické identifikaci a službách vytvářejících důvěru",
)
EIDAS_VERSION = ActVersion(
    version_id="eu/32014R0910/oj",
    act_id="eu/32014R0910",
    valid_from="2014-09-17",
    valid_to=None,
    is_promulgated=True,
    source_iri="http://data.europa.eu/eli/reg/2014/910/oj",
    retrieved_on="2026-11-30",
)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "law_db" / "metadata.sqlite"


@pytest.fixture
def store(path: Path) -> SqliteMetadataStore:
    """Prázdné úložiště s manifestem."""
    store = SqliteMetadataStore(path)
    store.reset(MANIFEST)
    return store


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def test_reset_stores_the_manifest(path: Path) -> None:
    SqliteMetadataStore(path).reset(MANIFEST)

    assert SqliteMetadataStore(path).manifest() == MANIFEST


def test_reset_replaces_the_manifest(store: SqliteMetadataStore) -> None:
    other_model = replace(MANIFEST, embedding=replace(E5_PROFILE, model="bge-m3", query_prefix=""))

    store.reset(other_model)

    assert store.manifest() == other_model


def test_manifest_of_a_database_without_metadata_raises(path: Path) -> None:
    with pytest.raises(MissingManifestError):
        SqliteMetadataStore(path).manifest()


def test_asking_for_the_manifest_does_not_create_the_database(path: Path) -> None:
    with pytest.raises(MissingManifestError):
        SqliteMetadataStore(path).manifest()

    assert not path.exists()


def test_manifest_of_a_metadata_file_without_tables_raises(path: Path) -> None:
    path.parent.mkdir()
    path.touch()

    with pytest.raises(MissingManifestError):
        SqliteMetadataStore(path).manifest()


def test_manifest_written_in_an_older_schema_raises_with_its_version(path: Path) -> None:
    path.parent.mkdir()
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA_2_MANIFEST)

    with pytest.raises(OutdatedManifestError, match="schématu 2") as error:
        SqliteMetadataStore(path).manifest()

    assert error.value.schema_version == 2


# ---------------------------------------------------------------------------
# Revize metadat
# ---------------------------------------------------------------------------

NOTE_TABLE = create_table_migration("note")
LABEL_TABLE = create_table_migration("label")


def test_reset_applies_every_migration(path: Path) -> None:
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE, LABEL_TABLE))

    store.reset(MANIFEST)

    assert store.revision() == 2
    assert {"note", "label"} <= set(table_names(path))


def test_reset_discards_what_tables_of_migrations_held(path: Path) -> None:
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE,))
    store.reset(MANIFEST)
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO note VALUES ('stará poznámka')")

    store.reset(MANIFEST)

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT * FROM note").fetchall() == []


def test_database_built_before_revisions_is_in_revision_zero(path: Path) -> None:
    SqliteMetadataStore(path, migrations=()).reset(MANIFEST)

    assert SqliteMetadataStore(path, migrations=(NOTE_TABLE,)).revision() == 0


def test_migrate_brings_a_database_of_an_older_revision_up_to_date(path: Path) -> None:
    older = SqliteMetadataStore(path, migrations=())
    older.reset(MANIFEST)
    older.register(OZ_ACT, OZ_ACT_VERSION)
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE, LABEL_TABLE))

    store.migrate()

    assert store.revision() == 2
    assert {"note", "label"} <= set(table_names(path))
    assert (store.manifest(), store.acts()) == (MANIFEST, [OZ_ACT])


def failing_migration(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE TABLE half_done (value TEXT) STRICT")
    raise sqlite3.OperationalError("krok selhal")


def test_failed_migration_leaves_the_database_in_its_revision(path: Path) -> None:
    SqliteMetadataStore(path, migrations=()).reset(MANIFEST)
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE, failing_migration))

    with pytest.raises(sqlite3.OperationalError):
        store.migrate()

    assert store.revision() == 0
    assert not {"note", "half_done"} & set(table_names(path))


def test_requiring_a_revision_the_database_lacks_raises_with_advice(path: Path) -> None:
    SqliteMetadataStore(path, migrations=(NOTE_TABLE,)).reset(MANIFEST)
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE, LABEL_TABLE))

    with pytest.raises(OutdatedMetadataError, match=r"revizi 1.*revizi 2.*law_update\.py") as error:
        store.require_revision(2)

    assert (error.value.revision, error.value.required_revision) == (1, 2)


def test_requiring_the_revision_the_database_has_passes(path: Path) -> None:
    store = SqliteMetadataStore(path, migrations=(NOTE_TABLE,))
    store.reset(MANIFEST)

    store.require_revision(1)


# ---------------------------------------------------------------------------
# Akty a znění
# ---------------------------------------------------------------------------


def test_register_stores_the_act_and_its_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)

    assert store.acts() == [OZ_ACT]
    assert store.versions(OZ_ACT.act_id) == [OZ_ACT_VERSION]


def test_register_adds_another_version_of_a_known_act(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(OZ_ACT, OZ_ACT_VERSION)

    assert store.acts() == [OZ_ACT]
    assert store.versions(OZ_ACT.act_id) == [OZ_ACT_VERSION, OZ_VERSION_2027]


def test_register_replaces_the_record_of_a_known_version(store: SqliteMetadataStore) -> None:
    """Novela ukončí účinnost znění a nové stažení ho znovu ověří."""
    store.register(OZ_ACT, OZ_ACT_VERSION)
    ended = replace(OZ_ACT_VERSION, valid_to="2026-12-31", retrieved_on="2027-03-01")

    store.register(OZ_ACT, ended)

    assert store.versions(OZ_ACT.act_id) == [ended]


def test_register_replaces_the_record_of_a_known_act(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    recited = replace(OZ_ACT, citation="89/2012 Sb. (občanský zákoník)")

    store.register(recited, OZ_VERSION_2027)

    assert store.acts() == [recited]
    assert store.versions(OZ_ACT.act_id) == [OZ_ACT_VERSION, OZ_VERSION_2027]


def test_register_stores_an_act_of_a_source_without_collections(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.acts() == [OZ_ACT, EIDAS]
    assert store.versions(EIDAS.act_id) == [EIDAS_VERSION]


PART_ONE = Division(path="/dokument/norma/cast_1", label="ČÁST PRVNÍ", heading="OBECNÁ ČÁST")
OZ_OUTLINE = [
    OutlineEntry(division=PART_ONE, depth=1, first_unit="§ 1", last_unit="§ 654", unit_count=700)
]


def test_register_stores_the_outline_of_the_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION, OZ_OUTLINE)

    assert store.outline(OZ_ACT_VERSION.version_id) == OZ_OUTLINE


def test_register_replaces_the_outline_of_a_known_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION, OZ_OUTLINE)
    renamed = [replace(OZ_OUTLINE[0], division=replace(PART_ONE, heading="Obecná část"))]

    store.register(OZ_ACT, OZ_ACT_VERSION, renamed)

    assert store.outline(OZ_ACT_VERSION.version_id) == renamed


def test_update_replaces_the_record_of_a_known_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    ended = replace(OZ_ACT_VERSION, valid_to="2026-06-30")

    store.update(ended)

    assert store.versions(OZ_ACT.act_id) == [ended]


def test_remove_forgets_the_version_and_keeps_other_versions_of_the_act(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(OZ_ACT, OZ_VERSION_2027)

    store.remove(OZ_VERSION_2027.version_id)

    assert store.acts() == [OZ_ACT]
    assert store.versions(OZ_ACT.act_id) == [OZ_ACT_VERSION]


def test_remove_forgets_the_outline_of_the_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION, OZ_OUTLINE)

    store.remove(OZ_ACT_VERSION.version_id)

    assert store.outline(OZ_ACT_VERSION.version_id) == []


def test_remove_forgets_the_act_with_its_last_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(EIDAS, EIDAS_VERSION)

    store.remove(OZ_ACT_VERSION.version_id)

    assert store.acts() == [EIDAS]


def test_versions_from_lists_the_versions_of_acts_of_one_source(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(EIDAS, EIDAS_VERSION)
    store.register(OZ_ACT, OZ_ACT_VERSION)

    assert store.versions_from("esbirka") == [OZ_ACT_VERSION, OZ_VERSION_2027]


def test_reset_forgets_acts_and_versions(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)

    store.reset(MANIFEST)

    assert store.acts() == []
    assert store.versions(OZ_ACT.act_id) == []


# ---------------------------------------------------------------------------
# Datum dat
# ---------------------------------------------------------------------------


def test_data_dates_are_the_oldest_day_of_retrieval_of_each_source(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.data_dates() == {"esbirka": "2026-11-27", "eurlex": "2026-11-30"}


def test_database_without_versions_has_no_data_dates(store: SqliteMetadataStore) -> None:
    assert store.data_dates() == {}


# ---------------------------------------------------------------------------
# Aliasy aktů
# ---------------------------------------------------------------------------


def test_replace_aliases_stores_them_by_act(store: SqliteMetadataStore) -> None:
    store.replace_aliases({"cz/sb/2012/89": ["OZ", "NOZ"], "cz/sb/2012/90": ["ZOK"]})

    assert store.aliases() == {"cz/sb/2012/89": ["OZ", "NOZ"], "cz/sb/2012/90": ["ZOK"]}


def test_replace_aliases_forgets_the_previous_ones(store: SqliteMetadataStore) -> None:
    store.replace_aliases({"cz/sb/2012/89": ["OZ", "NOZ"]})

    store.replace_aliases({"cz/sb/2012/90": ["ZOK"]})

    assert store.aliases() == {"cz/sb/2012/90": ["ZOK"]}


# ---------------------------------------------------------------------------
# Čtení pro server
# ---------------------------------------------------------------------------


def test_versions_starting_between_lists_versions_effective_from_inside_the_range(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.versions_starting_between("2026-01-01", "2027-01-01") == [OZ_VERSION_2027]
    assert store.versions_starting_between("2014-01-01", "2026-01-01") == [
        EIDAS_VERSION,
        OZ_ACT_VERSION,
    ]


def test_versions_effective_on_lists_versions_of_every_act_in_force_on_the_day(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.versions_effective_on("2026-12-31") == [OZ_ACT_VERSION, EIDAS_VERSION]
    assert store.versions_effective_on("2027-01-01") == [OZ_VERSION_2027, EIDAS_VERSION]


def test_version_count_counts_the_versions_of_every_act(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.version_count() == 3


# ---------------------------------------------------------------------------
# Katalog všech aktů


AMENDING_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2025/270",
    source_key="sb/2025/270",
    year=2025,
    number="270",
    citation="270/2025 Sb.",
    title="Zákon, kterým se mění občanský zákoník",
)
OZ_AMENDMENT = Amendment("cz/sb/2025/270", OZ_ACT.act_id, "2026-01-01")
OTHER_AMENDMENT = Amendment("cz/sb/2025/270", "cz/sb/2012/90", "2026-01-01")


def act_catalog(*amendments: Amendment) -> ActCatalog:
    return ActCatalog(
        source_system="esbirka", acts=[OZ_ACT, AMENDING_ACT], amendments=list(amendments)
    )


def test_catalog_acts_are_every_act_of_the_stored_catalog(store: SqliteMetadataStore) -> None:
    store.replace_act_catalog(act_catalog())

    assert store.catalog_acts() == [OZ_ACT, AMENDING_ACT]


def test_new_catalog_replaces_the_stored_one(store: SqliteMetadataStore) -> None:
    store.replace_act_catalog(act_catalog(OZ_AMENDMENT))

    store.replace_act_catalog(ActCatalog("esbirka", acts=[OZ_ACT], amendments=[]))

    assert store.catalog_acts() == [OZ_ACT]
    assert store.amendments_of(OZ_ACT.act_id) == []


def test_amendments_of_an_act_are_the_changes_made_to_it(store: SqliteMetadataStore) -> None:
    store.replace_act_catalog(act_catalog(OZ_AMENDMENT, OTHER_AMENDMENT))

    assert store.amendments_of(OZ_ACT.act_id) == [OZ_AMENDMENT]


def test_amendments_by_an_act_are_the_changes_it_made(store: SqliteMetadataStore) -> None:
    store.replace_act_catalog(act_catalog(OTHER_AMENDMENT, OZ_AMENDMENT))

    assert store.amendments_by("cz/sb/2025/270") == [OZ_AMENDMENT, OTHER_AMENDMENT]


def test_database_without_a_catalog_has_no_catalog_acts(store: SqliteMetadataStore) -> None:
    assert store.catalog_acts() == []


def test_repeal_days_are_the_repeals_of_the_stored_catalog(store: SqliteMetadataStore) -> None:
    catalog = replace(act_catalog(), repeals=[Repeal(AMENDING_ACT.act_id, "2026-01-02")])

    store.replace_act_catalog(catalog)

    assert store.repeal_days() == {AMENDING_ACT.act_id: "2026-01-02"}


def test_database_of_revision_0_has_no_repeal_days(path: Path) -> None:
    SqliteMetadataStore(path, migrations=()).reset(MANIFEST)

    assert SqliteMetadataStore(path).repeal_days() == {}


def oz_change(number: str, day: str, kind: UnitChangeKind = UnitChangeKind.AMENDED) -> UnitChange:
    return UnitChange(OZ_ACT.act_id, UnitKind.PARAGRAPH, number, day, AMENDING_ACT.act_id, kind)


def test_unit_changes_are_the_changes_of_one_unit_newest_first(
    store: SqliteMetadataStore,
) -> None:
    changes = [
        oz_change("2079", "2018-07-01"),
        oz_change("2079", "2026-01-01"),
        oz_change("2080", "2026-01-01", UnitChangeKind.REPEALED),
    ]
    store.replace_act_catalog(replace(act_catalog(), unit_changes=changes))

    assert store.unit_changes(OZ_ACT.act_id, UnitKind.PARAGRAPH, "2079") == [
        oz_change("2079", "2026-01-01"),
        oz_change("2079", "2018-07-01"),
    ]


def test_unit_changes_between_days_are_those_after_the_first_until_the_second(
    store: SqliteMetadataStore,
) -> None:
    changes = [
        oz_change("1", "2025-01-01"),
        oz_change("3", "2026-01-01"),
        oz_change("2", "2026-01-01"),
        oz_change("4", "2027-01-01"),
    ]
    store.replace_act_catalog(replace(act_catalog(), unit_changes=changes))

    assert store.unit_changes_between(OZ_ACT.act_id, "2025-01-01", "2026-01-01") == [
        oz_change("2", "2026-01-01"),
        oz_change("3", "2026-01-01"),
    ]


def test_new_catalog_replaces_the_unit_changes(store: SqliteMetadataStore) -> None:
    store.replace_act_catalog(replace(act_catalog(), unit_changes=[oz_change("1", "2026-01-01")]))

    store.replace_act_catalog(act_catalog())

    assert store.unit_changes(OZ_ACT.act_id, UnitKind.PARAGRAPH, "1") == []


def test_database_of_an_older_revision_has_no_unit_changes(path: Path) -> None:
    SqliteMetadataStore(path, migrations=MIGRATIONS[:REPEAL_REVISION]).reset(MANIFEST)
    store = SqliteMetadataStore(path)

    assert store.unit_changes(OZ_ACT.act_id, UnitKind.PARAGRAPH, "1") == []
    assert store.unit_changes_between(OZ_ACT.act_id, "2025-01-01", "2026-01-01") == []


EIDAS_ACT = Act(
    act_id="eu/reg/2014/910",
    source_system="eurlex",
    source_key="32014R0910",
    source_iri="http://data.europa.eu/eli/reg/2014/910/oj",
    jurisdiction="eu",
    collection=None,
    year=2014,
    number="910",
    citation="nařízení (EU) č. 910/2014",
    title="Nařízení o elektronické identifikaci a službách vytvářejících důvěru",
)
EIDAS_AMENDING_ACT = replace(
    EIDAS_ACT,
    act_id="eu/reg/2024/1183",
    source_key="32024R1183",
    source_iri="http://data.europa.eu/eli/reg/2024/1183/oj",
    year=2024,
    number="1183",
    citation="nařízení (EU) 2024/1183",
    title="Nařízení, kterým se mění nařízení (EU) č. 910/2014",
)
EIDAS_AMENDMENT = Amendment(EIDAS_AMENDING_ACT.act_id, EIDAS_ACT.act_id, "2024-05-20")


def eurlex_catalog() -> ActCatalog:
    return ActCatalog(
        source_system="eurlex",
        acts=[EIDAS_ACT, EIDAS_AMENDING_ACT],
        amendments=[EIDAS_AMENDMENT],
    )


def test_replacing_the_catalog_of_one_source_keeps_the_catalog_of_another(
    store: SqliteMetadataStore,
) -> None:
    eidas_change = UnitChange(
        EIDAS_ACT.act_id,
        UnitKind.ARTICLE,
        "5a",
        "2024-05-20",
        EIDAS_AMENDING_ACT.act_id,
        UnitChangeKind.INSERTED,
    )
    store.replace_act_catalog(replace(eurlex_catalog(), unit_changes=[eidas_change]))
    store.replace_act_catalog(act_catalog(OZ_AMENDMENT))

    store.replace_act_catalog(ActCatalog("esbirka", acts=[OZ_ACT], amendments=[]))

    assert store.catalog_acts() == [OZ_ACT, EIDAS_ACT, EIDAS_AMENDING_ACT]
    assert store.amendments_of(EIDAS_ACT.act_id) == [EIDAS_AMENDMENT]
    assert store.amendments_of(OZ_ACT.act_id) == []
    assert store.unit_changes(EIDAS_ACT.act_id, UnitKind.ARTICLE, "5a") == [eidas_change]


def eidas_correction(published_on: str) -> Correction:
    return Correction(
        EIDAS_ACT.act_id,
        published_on,
        f"32014R0910R({published_on[-2:]})",
        f"http://data.europa.eu/eli/reg/2014/910/corrigendum/{published_on}/oj",
    )


def eidas_application(day: str, kind: ApplicationKind = ApplicationKind.ACT) -> ApplicationDay:
    return ApplicationDay(EIDAS_ACT.act_id, day, kind, "čl. 52 odst. 2")


def test_corrections_of_an_act_are_those_of_the_stored_catalog_oldest_first(
    store: SqliteMetadataStore,
) -> None:
    corrections = [eidas_correction("2015-01-29"), eidas_correction("2014-11-12")]

    store.replace_act_catalog(replace(eurlex_catalog(), corrections=corrections))

    assert store.corrections(EIDAS_ACT.act_id) == [
        eidas_correction("2014-11-12"),
        eidas_correction("2015-01-29"),
    ]


def test_application_days_of_an_act_are_those_of_the_stored_catalog_in_day_order(
    store: SqliteMetadataStore,
) -> None:
    days = [eidas_application("2016-07-01"), eidas_application("2014-09-17", ApplicationKind.PART)]

    store.replace_act_catalog(replace(eurlex_catalog(), application_days=days))

    assert store.application_days(EIDAS_ACT.act_id) == [
        eidas_application("2014-09-17", ApplicationKind.PART),
        eidas_application("2016-07-01"),
    ]


def test_new_catalog_of_the_source_replaces_its_corrections_and_application_days(
    store: SqliteMetadataStore,
) -> None:
    store.replace_act_catalog(
        replace(
            eurlex_catalog(),
            corrections=[eidas_correction("2014-11-12")],
            application_days=[eidas_application("2016-07-01")],
        )
    )
    store.replace_act_catalog(ActCatalog("esbirka", acts=[OZ_ACT], amendments=[]))
    assert store.corrections(EIDAS_ACT.act_id) == [eidas_correction("2014-11-12")]

    store.replace_act_catalog(eurlex_catalog())

    assert store.corrections(EIDAS_ACT.act_id) == []
    assert store.application_days(EIDAS_ACT.act_id) == []


def test_database_of_an_older_revision_has_no_corrections_or_application_days(
    path: Path,
) -> None:
    SqliteMetadataStore(path, migrations=MIGRATIONS[:REFERENCE_REVISION]).reset(MANIFEST)
    store = SqliteMetadataStore(path)

    assert store.corrections(EIDAS_ACT.act_id) == []
    assert store.application_days(EIDAS_ACT.act_id) == []


def test_new_catalog_replaces_amendments_of_acts_missing_in_every_catalog(
    store: SqliteMetadataStore,
) -> None:
    store.replace_act_catalog(act_catalog(OTHER_AMENDMENT))

    store.replace_act_catalog(act_catalog())

    assert store.amendments_by(AMENDING_ACT.act_id) == []


# ---------------------------------------------------------------------------
# Odkazy jednotek
# ---------------------------------------------------------------------------


def oz_reference(
    number: str, target_number: str | None, act_id: str = "cz/sb/2012/89"
) -> Reference:
    return Reference(
        unit=UnitKind.PARAGRAPH,
        number=number,
        target_act_id=act_id,
        target_unit=UnitKind.PARAGRAPH if target_number else None,
        target_number=target_number,
        kind=ReferenceKind.REFERENCE,
        citation=f"§ {target_number}" if target_number else "zákon",
    )


def test_references_from_a_unit_are_those_registered_with_its_version_in_order(
    store: SqliteMetadataStore,
) -> None:
    references = (oz_reference("2", "9"), oz_reference("1", "3"), oz_reference("2", "4"))

    store.register(OZ_ACT, OZ_ACT_VERSION, references=references)

    assert store.references_from(OZ_ACT_VERSION.version_id, UnitKind.PARAGRAPH, "2") == [
        oz_reference("2", "9"),
        oz_reference("2", "4"),
    ]


def test_registering_a_version_again_replaces_its_references(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION, references=(oz_reference("2", "9"),))

    store.register(OZ_ACT, OZ_ACT_VERSION, references=(oz_reference("2", "4"),))

    assert store.references_from(OZ_ACT_VERSION.version_id, UnitKind.PARAGRAPH, "2") == [
        oz_reference("2", "4")
    ]


def test_remove_forgets_the_references_of_the_version(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION, references=(oz_reference("2", "9"),))

    store.remove(OZ_ACT_VERSION.version_id)

    assert store.references_from(OZ_ACT_VERSION.version_id, UnitKind.PARAGRAPH, "2") == []


def test_references_to_a_unit_come_with_the_version_they_are_registered_with(
    store: SqliteMetadataStore,
) -> None:
    to_vat = oz_reference("5", "57", act_id="cz/sb/2004/235")
    store.register(OZ_ACT, OZ_ACT_VERSION, references=(to_vat, oz_reference("5", "57")))
    store.register(OZ_ACT, OZ_VERSION_2027, references=(to_vat,))

    found = store.references_to("cz/sb/2004/235", UnitKind.PARAGRAPH, "57")

    assert found == [
        VersionReference(OZ_ACT_VERSION.version_id, to_vat),
        VersionReference(OZ_VERSION_2027.version_id, to_vat),
    ]


def test_references_to_an_act_are_those_naming_the_act_as_a_whole(
    store: SqliteMetadataStore,
) -> None:
    to_act = oz_reference("5", None, act_id="cz/sb/2004/235")
    to_unit = oz_reference("5", "57", act_id="cz/sb/2004/235")
    store.register(OZ_ACT, OZ_ACT_VERSION, references=(to_act, to_unit))

    found = store.references_to("cz/sb/2004/235", None, None)

    assert found == [VersionReference(OZ_ACT_VERSION.version_id, to_act)]


def test_database_of_an_older_revision_has_no_references(path: Path) -> None:
    SqliteMetadataStore(path, migrations=MIGRATIONS[:UNIT_HISTORY_REVISION]).reset(MANIFEST)
    store = SqliteMetadataStore(path)
    store.register(OZ_ACT, OZ_ACT_VERSION, references=(oz_reference("2", "9"),))

    assert store.references_from(OZ_ACT_VERSION.version_id, UnitKind.PARAGRAPH, "2") == []
    assert store.references_to(OZ_ACT.act_id, UnitKind.PARAGRAPH, "9") == []
