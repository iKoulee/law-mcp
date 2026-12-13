"""Testy čtení odkazů mezi ustanoveními z dumpu 008 (PravniAktOdkaz)."""

from __future__ import annotations

import json
from typing import Any

from conftest import DUMP_FIXTURES
from esbirka_reference_dump import DumpReference, references_from_item
from law_model import Reference, ReferenceKind, UnitKind

SOURCE = "cz/sb/2015/136/2026-10-31/dokument/norma/par_2/odst_1"
DOCUMENT = 2079125


def reference_item(
    kind: str, source: str | None, targets: list[str], citation: str = "citace"
) -> dict[str, Any]:
    """Odkaz dumpu 008: zdrojový fragment znění, cílové fragmenty a typ vazby."""
    return {
        "typ": "právní-akt-odkaz",
        "odkaz-citace-cíl": citation,
        "cis-esb-typ-vazba-odkazu-položka": kind,
        "znění-fragment-cíl": [
            {"iri": f"esel-esb:eli/{target}", "znění-dokument-id": DOCUMENT, "kotva": None}
            for target in targets
        ],
        "znění-fragment-zdroj": None
        if source is None
        else {"iri": f"esel-esb:eli/{source}", "znění-dokument-id": DOCUMENT},
    }


def paragraph_2(
    target_act_id: str,
    target_unit: UnitKind | None,
    target_number: str | None,
    kind: ReferenceKind = ReferenceKind.REFERENCE,
) -> DumpReference:
    reference = Reference(
        UnitKind.PARAGRAPH, "2", target_act_id, target_unit, target_number, kind, "citace"
    )
    return DumpReference(DOCUMENT, reference)


def test_reference_to_a_provision_of_another_act_names_the_act_and_the_unit() -> None:
    target = "cz/sb/1994/200/2024-07-01/dokument/norma/cast_1/par_3/odst_1"

    references = references_from_item(reference_item("JINEUSTAN", SOURCE, [target]))

    assert references == [paragraph_2("cz/sb/1994/200", UnitKind.PARAGRAPH, "3")]


def test_reference_to_a_whole_act_has_no_target_unit() -> None:
    target = "cz/sb/1994/200/2024-07-01/dokument"

    references = references_from_item(reference_item("JINYPRED", SOURCE, [target]))

    assert references == [paragraph_2("cz/sb/1994/200", None, None)]


def test_implementing_regulation_is_its_own_kind_of_reference() -> None:
    target = "cz/sb/2016/37/0000-00-00/dokument"

    references = references_from_item(reference_item("PROVADECI", SOURCE, [target]))

    assert references == [paragraph_2("cz/sb/2016/37", None, None, kind=ReferenceKind.IMPLEMENTING)]


def test_reference_within_its_own_unit_is_left_out() -> None:
    target = "cz/sb/2015/136/2026-10-31/dokument/norma/par_2/odst_3"

    assert references_from_item(reference_item("INTUSTAN", SOURCE, [target])) == []


def test_reference_to_a_footnote_is_left_out() -> None:
    target = "cz/sb/2015/136/2026-10-31/dokument/poznamkypodcarou/ppc_4"

    assert references_from_item(reference_item("POZNAMKA", SOURCE, [target])) == []


def test_reference_from_outside_any_unit_is_left_out() -> None:
    source = "cz/sb/2015/136/2026-10-31/dokument/prefix/frag_8618229"
    target = "cz/sb/2014/234/2015-01-01/dokument"

    assert references_from_item(reference_item("JINYPRED", source, [target])) == []


def test_record_without_a_source_gives_no_reference() -> None:
    target = "cz/sb/2014/234/2015-01-01/dokument"

    assert references_from_item(reference_item("JINYPRED", None, [target])) == []


def test_target_inside_an_act_but_outside_any_unit_is_left_out() -> None:
    target = "cz/sb/1994/200/2024-07-01/dokument/norma/cast_1/frag_44"

    assert references_from_item(reference_item("JINEUSTAN", SOURCE, [target])) == []


def test_every_target_of_a_record_is_a_reference() -> None:
    targets = [
        "cz/sb/1994/200/2024-07-01/dokument/norma/par_3",
        "cz/sb/1994/200/2024-07-01/dokument/norma/par_4/odst_1",
    ]

    references = references_from_item(reference_item("JINEUSTAN", SOURCE, targets))

    assert references == [
        paragraph_2("cz/sb/1994/200", UnitKind.PARAGRAPH, "3"),
        paragraph_2("cz/sb/1994/200", UnitKind.PARAGRAPH, "4"),
    ]


def test_excerpt_gives_references_of_the_treaty_articles() -> None:
    items = json.loads((DUMP_FIXTURES / "references_excerpt.json").read_text())["položky"]

    references = [
        found.reference
        for item in items
        for found in references_from_item(item)
        if found.document_id == 219539
    ]

    assert [(ref.number, ref.target_number, ref.citation) for ref in references] == [
        ("3", "1", "článcích 1"),
        ("3", "2", "2"),
    ]
