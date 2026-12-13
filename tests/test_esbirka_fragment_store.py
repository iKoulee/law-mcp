"""Testy úložiště fragmentů vybraných znění složeného z dumpů 003 a 004."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from conftest import DUMP_FIXTURES, FRAGMENTS_QUERY, FakeSparqlClient, hier_key
from esbirka_catalog import EsbirkaCatalog
from esbirka_dump import iter_dump_items
from esbirka_fragment_dump import DumpNode, DumpText, node_from_item, text_from_item
from esbirka_fragment_store import MissingStoreError, SelectedVersion, SqliteFragmentStore
from esbirka_fragments import EmptyVersionError
from esbirka_model import IRI_BASE, Fragment, Version
from esbirka_reference_dump import DumpReference
from esbirka_version_dump import UnitCount, VersionRecord
from law_model import Reference, ReferenceKind, UnitKind

TREATY = Version(
    iri=f"{IRI_BASE}eli/cz/sm/2000/1/0000-00-00", valid_from="0000-00-00", valid_to=None
)
TREATY_DOCUMENT = 219539
TREATY_TITLE = "Sdělení Ministerstva zahraničních věcí o sjednání Dohody"


def selected(version: Version = TREATY, document_id: int = TREATY_DOCUMENT) -> VersionRecord:
    """Znění vybrané do rozsahu, jak ho popisuje dump 001."""
    return VersionRecord(
        version=version,
        document_id=document_id,
        act="sm/2000/1",
        citation="1/2000 Sb. m. s.",
        title=TREATY_TITLE,
        collection="sm",
        subtype="MSSMLOUVA",
        act_kind="NOPRAKT",
        publication_state="PUBLIKOV",
        repealed_on=None,
        units=UnitCount(articles=1),
    )


def node(
    path: str, hierarchy: str, fragment_id: int, *, document_id: int = TREATY_DOCUMENT
) -> DumpNode:
    return DumpNode(
        document_id=document_id,
        iri=TREATY.iri + path,
        hierarchy=hierarchy,
        citation=None,
        fragment_id=fragment_id,
    )


@pytest.fixture
def store(tmp_path: Path) -> SqliteFragmentStore:
    store = SqliteFragmentStore(tmp_path / "fragments.sqlite")
    store.reset()
    store.add_versions([selected()])
    return store


def test_fragments_of_a_version_join_its_nodes_with_their_texts(
    store: SqliteFragmentStore,
) -> None:
    store.add_nodes([node("/dokument/norma/cl_1", "/2/1/", 11)])
    store.add_texts([DumpText(fragment_id=11, kind="Clanek", markup="Čl. <var>1</var>")])

    assert store.fragments(TREATY) == [
        Fragment(
            path="/dokument/norma/cl_1",
            key=hier_key("/2/1/"),
            kind="Clanek",
            fragment_id=11,
            citation="",
            text="Čl. 1",
        )
    ]


def test_nodes_of_a_document_outside_the_selection_are_not_stored(
    store: SqliteFragmentStore,
) -> None:
    depublished = node("/dokument/norma/cl_1", "/2/1/", 11, document_id=2079113)

    assert store.add_nodes([depublished]) == 0


def test_texts_no_stored_node_refers_to_are_not_stored(store: SqliteFragmentStore) -> None:
    store.add_nodes([node("/dokument/norma/cl_1", "/2/1/", 11)])

    stored = store.add_texts([DumpText(11, "Clanek", "Čl. 1"), DumpText(99, "Paragraf", "§ 1")])

    assert stored == 1


def test_fragments_come_in_document_order(store: SqliteFragmentStore) -> None:
    store.add_nodes(
        [node("/dokument/norma/cl_10", "/2/10/", 20), node("/dokument/norma/cl_2", "/2/2/", 12)]
    )
    store.add_texts([DumpText(20, "Clanek", "Čl. 10"), DumpText(12, "Clanek", "Čl. 2")])

    assert [fragment.text for fragment in store.fragments(TREATY)] == ["Čl. 2", "Čl. 10"]


def test_fragments_of_a_version_without_stored_nodes_raise(store: SqliteFragmentStore) -> None:
    with pytest.raises(EmptyVersionError, match="dumpy 003 a 004 k němu text nemají"):
        store.fragments(TREATY)


# ---------------------------------------------------------------------------
# Výřezy skutečných dumpů
# ---------------------------------------------------------------------------

VERSION_136_2015 = Version(
    iri=f"{IRI_BASE}eli/cz/sb/2015/136/2026-10-31", valid_from="2026-10-31", valid_to=None
)


def recorded_store(tmp_path: Path, versions: list[VersionRecord]) -> SqliteFragmentStore:
    """Úložiště naplněné z nahraných výřezů dumpů 003 a 004."""
    store = SqliteFragmentStore(tmp_path / "fragments.sqlite")
    store.reset()
    store.add_versions(versions)
    with (DUMP_FIXTURES / "nodes_excerpt.json").open(encoding="utf-8") as stream:
        store.add_nodes(node_from_item(item) for item in iter_dump_items(stream))
    with (DUMP_FIXTURES / "texts_excerpt.json").open(encoding="utf-8") as stream:
        store.add_texts(text_from_item(item) for item in iter_dump_items(stream))
    return store


def test_dumps_give_the_same_tree_as_the_endpoint(
    tmp_path: Path, sparql_client: FakeSparqlClient
) -> None:
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "sm_2000_1_fragments.json")
    store = recorded_store(tmp_path, [selected()])

    assert store.fragments(TREATY) == EsbirkaCatalog(sparql_client).fragments(TREATY)


def test_nodes_of_another_document_of_the_same_version_iri_do_not_mix_in(
    tmp_path: Path,
) -> None:
    published = selected(VERSION_136_2015, document_id=2079125)
    store = recorded_store(tmp_path, [published])

    assert len(store.fragments(VERSION_136_2015)) == 33


def test_versions_lists_the_selected_versions_with_their_acts(store: SqliteFragmentStore) -> None:
    assert store.versions() == [
        SelectedVersion(
            act="sm/2000/1", citation="1/2000 Sb. m. s.", title=TREATY_TITLE, version=TREATY
        )
    ]


def test_versions_of_a_store_built_without_act_titles_raise(
    store: SqliteFragmentStore, tmp_path: Path
) -> None:
    """Úložiště z doby před názvy aktů nemá ve znění sloupec title."""
    with sqlite3.connect(tmp_path / "fragments.sqlite") as connection:
        connection.execute("ALTER TABLE version DROP COLUMN title")

    with pytest.raises(MissingStoreError, match="názvy aktů"):
        store.versions()


def test_store_that_was_never_filled_raises(tmp_path: Path) -> None:
    with pytest.raises(MissingStoreError, match=re.escape("fragments.sqlite")):
        SqliteFragmentStore(tmp_path / "fragments.sqlite").versions()


def test_published_lists_the_versions_the_source_publishes(store: SqliteFragmentStore) -> None:
    current = Version(iri=f"{IRI_BASE}eli/cz/sb/2012/89/2026-01-01", valid_from="2026-01-01",
                      valid_to="2026-12-31")  # fmt: skip
    store.add_published([selected(), selected(current, document_id=1)])

    assert store.published() == [current, TREATY]


def test_published_of_a_store_built_without_published_versions_raises(
    store: SqliteFragmentStore, tmp_path: Path
) -> None:
    """Úložiště z doby před katalogem vyhlášených znění tabulku published_version nemá."""
    with sqlite3.connect(tmp_path / "fragments.sqlite") as connection:
        connection.execute("DROP TABLE published_version")

    with pytest.raises(MissingStoreError, match="vyhlášená znění"):
        store.published()


def test_published_keeps_one_record_of_a_version_the_dump_repeats(
    store: SqliteFragmentStore,
) -> None:
    store.add_published([selected(), selected()])

    assert store.published() == [TREATY]


def treaty_reference(number: str, target_number: str, citation: str = "článku") -> Reference:
    return Reference(
        UnitKind.ARTICLE,
        number,
        "cz/sm/2000/1",
        UnitKind.ARTICLE,
        target_number,
        ReferenceKind.REFERENCE,
        citation,
    )


def test_references_of_a_version_are_those_from_its_document(
    store: SqliteFragmentStore,
) -> None:
    store.add_references(
        [
            DumpReference(TREATY_DOCUMENT, treaty_reference("3", "1")),
            DumpReference(4711, treaty_reference("5", "2")),
        ]
    )

    assert store.references(TREATY) == [treaty_reference("3", "1")]


def test_repeated_reference_of_a_version_is_read_once_with_its_first_citation(
    store: SqliteFragmentStore,
) -> None:
    store.add_references(
        [
            DumpReference(TREATY_DOCUMENT, treaty_reference("3", "1", "článcích 1")),
            DumpReference(TREATY_DOCUMENT, treaty_reference("3", "2")),
            DumpReference(TREATY_DOCUMENT, treaty_reference("3", "1", "článku 1")),
        ]
    )

    assert store.references(TREATY) == [
        treaty_reference("3", "1", "článcích 1"),
        treaty_reference("3", "2"),
    ]


def test_reference_to_a_whole_act_is_read_back_without_a_unit(
    store: SqliteFragmentStore,
) -> None:
    whole_act = Reference(
        UnitKind.ARTICLE, "3", "cz/sb/1994/200", None, None, ReferenceKind.IMPLEMENTING, "zákon"
    )
    store.add_references([DumpReference(TREATY_DOCUMENT, whole_act)])

    assert store.references(TREATY) == [whole_act]


def test_references_of_a_store_built_without_references_raise(
    store: SqliteFragmentStore, tmp_path: Path
) -> None:
    """Úložiště z doby před dumpem 008 tabulku unit_reference nemá."""
    with sqlite3.connect(tmp_path / "fragments.sqlite") as connection:
        connection.execute("DROP TABLE unit_reference")

    with pytest.raises(MissingStoreError, match="odkazy"):
        store.references(TREATY)
