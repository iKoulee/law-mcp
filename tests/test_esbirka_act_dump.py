"""Testy čtení katalogu aktů z dumpů 002 (akty), 007 (konsolidační vazby novel) a 001 (zrušení)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from act_catalog import ActCatalog
from conftest import DUMP_FIXTURES, OZ_ACT
from esbirka_act_dump import (
    act_catalog_from_dumps,
    act_from_item,
    amendments_from_items,
    unit_changes_from_items,
)
from law_model import Amendment, Repeal, UnitChange, UnitChangeKind, UnitKind

OZ_ITEM = {
    "typ": "právní-akt",
    "iri": "esel-esb:eli/cz/sb/2012/89",
    "akt-číslo-předpisu": "89",
    "akt-rok-předpisu": 2012,
    "akt-sbírka-kód": "sb",
    "akt-citace": "89/2012 Sb.",
    "akt-název-vyhlášený": "Zákon občanský zákoník",
}


def link(
    amending: str,
    target: str | None,
    source: str | None,
    effective: str,
    instruction: str = "UPRAVUJE",
) -> dict[str, Any]:
    """Konsolidační vazba dumpu 007: fragment novely, cílový a zdrojový fragment znění."""

    def fragment(iri: str | None) -> dict[str, Any] | None:
        return None if iri is None else {"iri": f"esel-esb:eli/{iri}", "znění-dokument-id": 1}

    return {
        "typ": "právní-akt-vazba-konsolidační",
        "vazba-konsolidační-účinnost-od": effective,
        "cis-esb-typ-novelizační-instrukce-položka": instruction,
        "znění-fragment-novela": fragment(amending),
        "znění-fragment-cíl": fragment(target),
        "znění-fragment-zdroj": fragment(source),
    }


AMENDING = "cz/sb/2025/270/0000-00-00/dokument/novela/cl_1/frag_5"
OZ_2026_PARAGRAPH = "cz/sb/2012/89/2026-01-01/dokument/norma/par_1/frag_7"
OZ_2025_PARAGRAPH = "cz/sb/2012/89/2025-07-01/dokument/norma/par_2/frag_9"


def test_act_of_dump_002_is_described_with_its_citation_and_title() -> None:
    assert act_from_item(OZ_ITEM) == OZ_ACT


def test_link_gives_the_amending_act_the_amended_act_and_the_day_of_effect() -> None:
    links = [link(AMENDING, OZ_2026_PARAGRAPH, OZ_2025_PARAGRAPH, "2026-01-01")]

    assert amendments_from_items(links) == [
        Amendment("cz/sb/2025/270", "cz/sb/2012/89", "2026-01-01")
    ]


def test_repealed_fragment_names_the_amended_act_by_its_source() -> None:
    links = [link(AMENDING, None, OZ_2025_PARAGRAPH, "2026-01-01")]

    assert [amendment.amended_act_id for amendment in amendments_from_items(links)] == [
        "cz/sb/2012/89"
    ]


def test_links_of_one_amendment_to_one_version_give_one_amendment() -> None:
    links = [link(AMENDING, OZ_2026_PARAGRAPH, None, "2026-01-01")] * 3

    assert len(amendments_from_items(links)) == 1


def test_link_without_a_fragment_of_the_amended_act_is_left_out() -> None:
    assert amendments_from_items([link(AMENDING, None, None, "2026-01-01")]) == []


def test_link_of_an_act_to_itself_is_left_out() -> None:
    own = "cz/sb/2012/89/2026-01-01/dokument/norma/par_1/frag_8"

    assert amendments_from_items([link(own, OZ_2026_PARAGRAPH, None, "2026-01-01")]) == []


def oz_change(number: str, kind: UnitChangeKind, unit: UnitKind = UnitKind.PARAGRAPH) -> UnitChange:
    return UnitChange("cz/sb/2012/89", unit, number, "2026-01-01", "cz/sb/2025/270", kind)


def test_link_into_a_subsection_changes_its_paragraph() -> None:
    subsection = "cz/sb/2012/89/2026-01-01/dokument/norma/cast_5/hlava_1/par_3025/odst_2"

    changes = unit_changes_from_items([link(AMENDING, subsection, None, "2026-01-01")])

    assert changes == [oz_change("3025", UnitChangeKind.AMENDED)]


OZ_2026 = "cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_2"
OZ_2025 = "cz/sb/2012/89/2025-07-01/dokument/norma/cast_1/hlava_2"


def test_link_inserting_a_whole_paragraph_inserts_it() -> None:
    inserted = link(AMENDING, f"{OZ_2026}/par_2549a", None, "2026-01-01", "VKLADA")

    assert unit_changes_from_items([inserted]) == [oz_change("2549a", UnitChangeKind.INSERTED)]


def test_link_repealing_a_whole_paragraph_repeals_it() -> None:
    repealed = link(AMENDING, None, f"{OZ_2025}/par_115", "2026-01-01", "ZRUSCAST")

    assert unit_changes_from_items([repealed]) == [oz_change("115", UnitChangeKind.REPEALED)]


def test_link_repealing_a_subsection_changes_its_paragraph() -> None:
    repealed = link(AMENDING, None, f"{OZ_2025}/par_164/odst_3", "2026-01-01", "ZRUSCAST")

    assert unit_changes_from_items([repealed]) == [oz_change("164", UnitChangeKind.AMENDED)]


def test_link_inserting_a_fragment_of_a_paragraph_changes_it() -> None:
    inserted = link(AMENDING, f"{OZ_2026}/par_757/frag_15", None, "2026-01-01", "VKLADA")

    assert unit_changes_from_items([inserted]) == [oz_change("757", UnitChangeKind.AMENDED)]


def test_paragraph_inserted_and_repealed_on_one_day_is_changed() -> None:
    links = [
        link(AMENDING, f"{OZ_2026}/par_30", None, "2026-01-01", "VKLADA"),
        link(AMENDING, None, f"{OZ_2025}/par_30", "2026-01-01", "ZRUSCAST"),
    ]

    assert unit_changes_from_items(links) == [oz_change("30", UnitChangeKind.AMENDED)]


def test_links_of_one_amendment_to_one_paragraph_on_one_day_give_one_change() -> None:
    links = [
        link(AMENDING, f"{OZ_2026}/par_757/odst_1", f"{OZ_2025}/par_757/odst_1", "2026-01-01"),
        link(AMENDING, f"{OZ_2026}/par_757/frag_15", None, "2026-01-01", "VKLADA"),
    ]

    assert unit_changes_from_items(links) == [oz_change("757", UnitChangeKind.AMENDED)]


def test_correction_alone_corrects_the_paragraph() -> None:
    corrected = link(AMENDING, f"{OZ_2026}/par_12/odst_5", None, "2026-01-01", "OPRAVRED")

    assert unit_changes_from_items([corrected]) == [oz_change("12", UnitChangeKind.CORRECTED)]


def test_correction_with_a_change_on_one_day_is_a_change() -> None:
    links = [
        link(AMENDING, f"{OZ_2026}/par_12/odst_5", None, "2026-01-01", "OPRAVRED"),
        link(AMENDING, f"{OZ_2026}/par_12/odst_6", None, "2026-01-01"),
    ]

    assert unit_changes_from_items(links) == [oz_change("12", UnitChangeKind.AMENDED)]


def test_article_inside_an_attachment_is_the_unit() -> None:
    article = "cz/sb/2012/89/2026-01-01/dokument/prilohy/priloha_1/cl_2/odst_1"

    changes = unit_changes_from_items([link(AMENDING, article, None, "2026-01-01")])

    assert changes == [oz_change("2", UnitChangeKind.AMENDED, UnitKind.ARTICLE)]


def test_attachment_without_articles_is_the_unit() -> None:
    attachment = "cz/sb/2012/89/2026-01-01/dokument/prilohy/priloha_3/frag_44"

    changes = unit_changes_from_items([link(AMENDING, attachment, None, "2026-01-01")])

    assert changes == [oz_change("3", UnitChangeKind.AMENDED, UnitKind.ATTACHMENT)]


def test_link_outside_any_unit_changes_no_unit() -> None:
    footnote = "cz/sb/2012/89/2026-01-01/dokument/poznamkypodcarou/ppc_1"

    assert unit_changes_from_items([link(AMENDING, footnote, None, "2026-01-01")]) == []


def test_link_of_an_act_to_its_own_unit_changes_no_unit() -> None:
    own = "cz/sb/2012/89/2026-01-01/dokument/norma/par_1/frag_8"

    assert unit_changes_from_items([link(own, f"{OZ_2026}/par_2", None, "2026-01-01")]) == []


def test_paragraph_inserted_with_its_subsections_is_inserted() -> None:
    links = [
        link(AMENDING, f"{OZ_2026}/par_30", None, "2026-01-01", "VKLADA"),
        link(AMENDING, f"{OZ_2026}/par_30/odst_1", None, "2026-01-01", "VKLADA"),
    ]

    assert unit_changes_from_items(links) == [oz_change("30", UnitChangeKind.INSERTED)]


def read_links_excerpt() -> list[dict[str, Any]]:
    """Výřez dumpu 007 (viz README výřezů)."""
    document = json.loads((DUMP_FIXTURES / "links_excerpt.json").read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = document["položky"]
    return items


def test_links_of_dump_007_give_one_change_per_unit_day_and_amendment() -> None:
    def change(
        act: str, unit: UnitKind, number: str, day: str, amending: str, kind: UnitChangeKind
    ) -> UnitChange:
        return UnitChange(f"cz/sb/{act}", unit, number, day, f"cz/sb/{amending}", kind)

    paragraph, attachment = UnitKind.PARAGRAPH, UnitKind.ATTACHMENT
    changed, inserted, repealed = (
        UnitChangeKind.AMENDED,
        UnitChangeKind.INSERTED,
        UnitChangeKind.REPEALED,
    )

    changes = unit_changes_from_items(read_links_excerpt())

    assert changes == [
        change("2000/1", paragraph, "12", "2000-07-01", "2000/n5", UnitChangeKind.CORRECTED),
        change("2012/89", paragraph, "115", "2017-02-28", "2016/460", repealed),
        change("2012/89", paragraph, "164", "2017-02-28", "2016/460", changed),
        change("2012/89", paragraph, "2549a", "2018-07-01", "2018/111", inserted),
        change("2012/89", paragraph, "3025", "2017-02-28", "2016/460", changed),
        change("2012/89", paragraph, "757", "2026-01-01", "2025/268", changed),
        UnitChange("cz/ul0/1945/230", attachment, "0", "1945-12-01", "cz/ul1/1945/517", changed),
    ]


def write_dump(path: Path, items: list[dict[str, Any]]) -> None:
    path.write_bytes(gzip.compress(json.dumps({"položky": items}, ensure_ascii=False).encode()))


def write_versions_excerpt(directory: Path) -> None:
    """Výřez dumpu 001; zrušený akt v něm je 14/1921 Sb. (zrušen 1. 1. 1953)."""
    excerpt = (DUMP_FIXTURES / "versions_excerpt.json").read_bytes()
    (directory / "001PravniAktZneni.json.gz").write_bytes(gzip.compress(excerpt))


def test_catalog_joins_the_acts_amendments_unit_changes_and_repeals_of_the_dumps(
    tmp_path: Path,
) -> None:
    write_versions_excerpt(tmp_path)
    write_dump(tmp_path / "002PravniAkt.json.gz", [OZ_ITEM])
    write_dump(
        tmp_path / "007PravniAktKonsolidacniVazba.json.gz",
        [link(AMENDING, OZ_2026_PARAGRAPH, None, "2026-01-01")],
    )

    catalog = act_catalog_from_dumps(tmp_path)

    assert catalog == ActCatalog(
        source_system="esbirka",
        acts=[OZ_ACT],
        amendments=[Amendment("cz/sb/2025/270", "cz/sb/2012/89", "2026-01-01")],
        repeals=[Repeal("cz/sb/1921/14", "1953-01-01")],
        unit_changes=[oz_change("1", UnitChangeKind.AMENDED)],
    )
