"""Testy čtení záznamů znění z dumpu 001 (PravniAktZneni)."""

from __future__ import annotations

from conftest import DUMP_FIXTURES, OZ_IRI
from esbirka_dump import DumpItem, iter_dump_items
from esbirka_model import Version
from esbirka_version_dump import UnitCount, count_units, version_record_from_item


def recorded_item(iri: str, state: str = "PUBLIKOV") -> DumpItem:
    """Záznam znění z nahraného výřezu dumpu 001."""
    with (DUMP_FIXTURES / "versions_excerpt.json").open(encoding="utf-8") as stream:
        for item in iter_dump_items(stream):
            if item["iri"] == iri and item["cis-esb-stav-vyhlášení-aktu-položka"] == state:
                return item
    raise LookupError(iri)


OZ_2026_ITEM = "esel-esb:eli/cz/sb/2012/89/2026-01-01"


def test_record_carries_the_version_with_full_iri_and_validity() -> None:
    record = version_record_from_item(recorded_item(OZ_2026_ITEM))

    assert record.version == Version(
        iri=f"{OZ_IRI}/2026-01-01", valid_from="2026-01-01", valid_to="2026-12-31"
    )


def test_record_names_the_act_and_its_collection() -> None:
    record = version_record_from_item(recorded_item("esel-esb:eli/cz/sm/2000/1/0000-00-00"))

    assert (record.act, record.collection) == ("sm/2000/1", "sm")


def test_record_carries_the_subtype_and_kind_of_the_act() -> None:
    record = version_record_from_item(recorded_item("esel-esb:eli/cz/sb/2024/10/2024-02-01"))

    assert (record.subtype, record.act_kind) == ("NARIZENI", "CISTNOV")


def test_record_carries_the_publication_state_of_the_version() -> None:
    record = version_record_from_item(
        recorded_item("esel-esb:eli/cz/sb/2015/136/2026-10-31", state="DEPUBLIK")
    )

    assert record.publication_state == "DEPUBLIK"


def test_record_carries_the_repeal_date_of_the_act() -> None:
    record = version_record_from_item(recorded_item("esel-esb:eli/cz/sb/1921/14/1921-02-18"))

    assert record.repealed_on == "1953-01-01"


def test_record_of_an_act_in_force_has_no_repeal_date() -> None:
    record = version_record_from_item(recorded_item(OZ_2026_ITEM))

    assert record.repealed_on is None


# ---------------------------------------------------------------------------
# Počty jednotek podle IRI fragmentů
# ---------------------------------------------------------------------------

VERSION = "esel-esb:eli/cz/sb/2004/235/2026-01-01/dokument"


def test_count_units_counts_paragraphs() -> None:
    iris = [
        f"{VERSION}/norma/cast_1/par_1",
        f"{VERSION}/norma/cast_1/par_1/odst_1",
        f"{VERSION}/norma/cast_1/par_2a",
    ]

    assert count_units(iris) == UnitCount(paragraphs=2)


def test_count_units_counts_articles() -> None:
    iris = [f"{VERSION}/norma/cl_1", f"{VERSION}/norma/cl_1/odst_1", f"{VERSION}/norma/cl_10a"]

    assert count_units(iris) == UnitCount(articles=2)


def test_count_units_skips_a_paragraph_nested_in_another_unit() -> None:
    iris = [f"{VERSION}/norma/cl_1", f"{VERSION}/norma/cl_1/bod_1/par_5"]

    assert count_units(iris) == UnitCount(articles=1)


def test_count_units_counts_attachments_by_their_headers() -> None:
    iris = [
        f"{VERSION}/prilohy",
        f"{VERSION}/prilohy/frag_101",
        f"{VERSION}/prilohy/priloha_1",
        f"{VERSION}/prilohy/priloha_1/frag_105",
        f"{VERSION}/prilohy/priloha_2",
    ]

    assert count_units(iris) == UnitCount(attachments=2)


def test_record_counts_the_units_of_its_fragments() -> None:
    record = version_record_from_item(recorded_item("esel-esb:eli/cz/sm/2000/1/0000-00-00"))

    assert record.units == UnitCount(articles=8)


def test_unit_counts_add_up_by_kind() -> None:
    total = UnitCount(paragraphs=3, attachments=1) + UnitCount(paragraphs=2, articles=4)

    assert total == UnitCount(paragraphs=5, articles=4, attachments=1)


def test_unit_count_total_sums_all_kinds() -> None:
    assert UnitCount(paragraphs=3, articles=2, attachments=1).total == 6


def test_record_carries_the_document_that_holds_the_version_tree() -> None:
    record = version_record_from_item(
        recorded_item("esel-esb:eli/cz/sb/2015/136/2026-10-31", state="DEPUBLIK")
    )

    assert record.document_id == 2079113


def test_record_carries_the_title_of_the_act() -> None:
    record = version_record_from_item(recorded_item(OZ_2026_ITEM))

    assert record.title == "Zákon občanský zákoník"


def test_record_carries_the_citation_of_the_act() -> None:
    record = version_record_from_item(recorded_item("esel-esb:eli/cz/sm/2000/1/0000-00-00"))

    assert record.citation == "1/2000 Sb. m. s."
