"""Testy čtení uzlů stromu znění (dump 003) a textů fragmentů (dump 004)."""

from __future__ import annotations

from conftest import DUMP_FIXTURES
from esbirka_dump import DumpItem, iter_dump_items
from esbirka_fragment_dump import DumpNode, DumpText, node_from_item, text_from_item

TREATY_VERSION = "https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sm/2000/1/0000-00-00"
TREATY_DOCUMENT = 219539


def recorded_node(iri: str, document_id: int = TREATY_DOCUMENT) -> DumpItem:
    """Záznam uzlu z nahraného výřezu dumpu 003."""
    with (DUMP_FIXTURES / "nodes_excerpt.json").open(encoding="utf-8") as stream:
        for item in iter_dump_items(stream):
            if item["iri"] == iri and item["znění-dokument-id"] == document_id:
                return item
    raise LookupError(iri)


def test_node_carries_its_document_full_iri_hierarchy_citation_and_fragment() -> None:
    node = node_from_item(
        recorded_node("esel-esb:eli/cz/sm/2000/1/0000-00-00/dokument/prilohy/cl_1")
    )

    assert node == DumpNode(
        document_id=TREATY_DOCUMENT,
        iri=f"{TREATY_VERSION}/dokument/prilohy/cl_1",
        hierarchy="/3/1/8/",
        citation="Příloha  Čl. 1",
        fragment_id=11068313,
    )


def test_node_without_citation_has_none() -> None:
    node = node_from_item(recorded_node("esel-esb:eli/cz/sm/2000/1/0000-00-00/dokument"))

    assert node.citation is None


def recorded_text(fragment_id: int) -> DumpItem:
    """Záznam textu z nahraného výřezu dumpu 004."""
    with (DUMP_FIXTURES / "texts_excerpt.json").open(encoding="utf-8") as stream:
        for item in iter_dump_items(stream):
            if item["fragment-id"] == fragment_id:
                return item
    raise LookupError(fragment_id)


def test_text_carries_its_fragment_kind_and_markup() -> None:
    text = text_from_item(recorded_text(11068313))

    assert text == DumpText(fragment_id=11068313, kind="Clanek", markup="Článek 1")


def test_text_of_a_virtual_node_has_no_markup() -> None:
    text = text_from_item(recorded_text(11068289))

    assert (text.kind, text.markup) == ("Virtual_Document", None)
