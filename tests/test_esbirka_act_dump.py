"""Testy čtení katalogu aktů z dumpů 002 (akty) a 007 (konsolidační vazby novel)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from act_catalog import ActCatalog
from conftest import DUMP_FIXTURES, OZ_ACT
from esbirka_act_dump import act_catalog_from_dumps, act_from_item, amendments_from_items
from law_model import Amendment, Repeal

OZ_ITEM = {
    "typ": "právní-akt",
    "iri": "esel-esb:eli/cz/sb/2012/89",
    "akt-číslo-předpisu": "89",
    "akt-rok-předpisu": 2012,
    "akt-sbírka-kód": "sb",
    "akt-citace": "89/2012 Sb.",
    "akt-název-vyhlášený": "Zákon občanský zákoník",
}


def link(amending: str, target: str | None, source: str | None, effective: str) -> dict[str, Any]:
    """Konsolidační vazba dumpu 007: fragment novely, cílový a zdrojový fragment znění."""

    def fragment(iri: str | None) -> dict[str, Any] | None:
        return None if iri is None else {"iri": f"esel-esb:eli/{iri}", "znění-dokument-id": 1}

    return {
        "typ": "právní-akt-vazba-konsolidační",
        "vazba-konsolidační-účinnost-od": effective,
        "cis-esb-typ-novelizační-instrukce-položka": "UPRAVUJE",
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


def write_dump(path: Path, items: list[dict[str, Any]]) -> None:
    path.write_bytes(gzip.compress(json.dumps({"položky": items}, ensure_ascii=False).encode()))


def write_versions_excerpt(directory: Path) -> None:
    """Výřez dumpu 001; zrušený akt v něm je 14/1921 Sb. (zrušen 1. 1. 1953)."""
    excerpt = (DUMP_FIXTURES / "versions_excerpt.json").read_bytes()
    (directory / "001PravniAktZneni.json.gz").write_bytes(gzip.compress(excerpt))


def test_catalog_joins_the_acts_amendments_and_repeals_of_the_dumps(tmp_path: Path) -> None:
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
    )
