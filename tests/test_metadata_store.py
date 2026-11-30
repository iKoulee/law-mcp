"""Testy úložiště metadat: manifest databáze, akty a jejich znění ve skutečném SQLite."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import OZ_ACT, OZ_ACT_VERSION
from law_model import Act, ActVersion, Manifest
from metadata_store import MissingManifestError, SqliteMetadataStore

MANIFEST = Manifest(schema_version=2, embedding_model="nomic-embed-text", embedding_dimensions=768)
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
    other_model = replace(MANIFEST, embedding_model="bge-m3", embedding_dimensions=1024)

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


def test_register_keeps_the_first_record_of_a_version(store: SqliteMetadataStore) -> None:
    """Chunky už zaindexovaného znění se nepřepisují, takže ani den jejich stažení."""
    store.register(OZ_ACT, OZ_ACT_VERSION)

    store.register(OZ_ACT, replace(OZ_ACT_VERSION, retrieved_on="2027-03-01"))

    assert store.versions(OZ_ACT.act_id) == [OZ_ACT_VERSION]


def test_register_stores_an_act_of_a_source_without_collections(
    store: SqliteMetadataStore,
) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)
    store.register(EIDAS, EIDAS_VERSION)

    assert store.acts() == [OZ_ACT, EIDAS]
    assert store.versions(EIDAS.act_id) == [EIDAS_VERSION]


def test_reset_forgets_acts_and_versions(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_ACT_VERSION)

    store.reset(MANIFEST)

    assert store.acts() == []
    assert store.versions(OZ_ACT.act_id) == []


# ---------------------------------------------------------------------------
# Datum dat
# ---------------------------------------------------------------------------


def test_data_date_is_the_oldest_day_of_retrieval(store: SqliteMetadataStore) -> None:
    store.register(OZ_ACT, OZ_VERSION_2027)
    store.register(OZ_ACT, OZ_ACT_VERSION)

    assert store.data_date() == OZ_ACT_VERSION.retrieved_on == "2026-11-27"


def test_data_date_of_a_database_without_versions_is_unknown(store: SqliteMetadataStore) -> None:
    assert store.data_date() is None
