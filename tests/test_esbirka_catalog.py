"""Testy katalogu e-Sbírky nad nahranými odpověďmi SPARQL endpointu."""

from __future__ import annotations

import re
from datetime import date

import pytest

from conftest import (
    CITATION_QUERY,
    FRAGMENTS_QUERY,
    OZ,
    OZ_2026,
    OZ_IRI,
    TODAY,
    VERSIONS_QUERY,
    FakeSparqlClient,
    hier_key,
)
from esbirka_catalog import (
    CatalogError,
    EmptyVersionError,
    EsbirkaCatalog,
    parse_hierarchy,
    pick_version,
)
from esbirka_model import Fragment, Version
from law_model import Act

# ---------------------------------------------------------------------------
# Citace a znění aktu
# ---------------------------------------------------------------------------


def test_act_describes_the_act_by_its_eli_and_citation(oz_catalog: EsbirkaCatalog) -> None:
    assert oz_catalog.act(OZ) == Act(
        act_id="cz/sb/2012/89",
        source_system="esbirka",
        source_key="sb/2012/89",
        source_iri=OZ_IRI,
        jurisdiction="cz",
        collection="sb",
        year=2012,
        number="89",
        citation="89/2012 Sb.",
    )


def test_act_asks_for_the_act_iri(oz_client: FakeSparqlClient) -> None:
    EsbirkaCatalog(oz_client).act(OZ)

    assert f"<{OZ_IRI}>" in oz_client.queries[0]


def test_act_of_unknown_act_raises(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_rows(CITATION_QUERY, [])

    with pytest.raises(CatalogError, match="sb/1900/1"):
        EsbirkaCatalog(sparql_client).act("sb/1900/1")


def test_versions_returns_all_versions_ordered_by_validity(oz_catalog: EsbirkaCatalog) -> None:
    versions = oz_catalog.versions(OZ)

    starts = [version.valid_from for version in versions]
    assert len(versions) == 21
    assert starts == sorted(starts)
    assert versions[-2] == OZ_2026


def test_versions_leaves_open_ended_version_without_end(oz_catalog: EsbirkaCatalog) -> None:
    latest = oz_catalog.versions(OZ)[-1]

    assert latest == Version(iri=f"{OZ_IRI}/2027-01-01", valid_from="2027-01-01", valid_to=None)


def test_versions_takes_missing_start_from_version_iri(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_rows(VERSIONS_QUERY, [{"version": f"{OZ_IRI}/2020-07-01"}])

    assert EsbirkaCatalog(sparql_client).versions(OZ) == [
        Version(iri=f"{OZ_IRI}/2020-07-01", valid_from="2020-07-01", valid_to=None)
    ]


def test_pick_version_returns_version_effective_on_day(oz_catalog: EsbirkaCatalog) -> None:
    assert pick_version(oz_catalog.versions(OZ), TODAY) == OZ_2026


def test_pick_version_returns_future_version_for_future_day(oz_catalog: EsbirkaCatalog) -> None:
    picked = pick_version(oz_catalog.versions(OZ), date(2027, 6, 1))

    assert picked.iri == f"{OZ_IRI}/2027-01-01"


def test_pick_version_before_first_version_raises(oz_catalog: EsbirkaCatalog) -> None:
    with pytest.raises(CatalogError, match="2012-01-01"):
        pick_version(oz_catalog.versions(OZ), date(2012, 1, 1))


def test_pick_version_prefers_consolidated_version_over_promulgated_text(
    oz_catalog: EsbirkaCatalog,
) -> None:
    """Vyhlášené znění (…/0000-00-00) nemá konec účinnosti a začíná stejný den
    jako první znění, pro rok 2012–2013 ale platí konsolidované znění 2012-03-22."""
    picked = pick_version(oz_catalog.versions(OZ), date(2012, 6, 1))

    assert picked.iri == f"{OZ_IRI}/2012-03-22"


def test_pick_version_falls_back_to_promulgated_text_without_consolidated_version() -> None:
    promulgated = Version(iri=f"{OZ_IRI}/0000-00-00", valid_from="2012-03-22", valid_to=None)

    assert pick_version([promulgated], date(2012, 6, 1)) == promulgated


# ---------------------------------------------------------------------------
# Strom fragmentů
# ---------------------------------------------------------------------------


def test_fragments_asks_for_the_version_iri(oz_client: FakeSparqlClient) -> None:
    EsbirkaCatalog(oz_client).fragments(OZ_2026)

    assert f"<{OZ_2026.iri}> s:má-fragment-znění" in oz_client.queries[0]


def test_fragments_of_a_version_without_any_fragment_raises(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_rows(FRAGMENTS_QUERY, [])

    with pytest.raises(EmptyVersionError, match=re.escape(OZ_2026.iri)):
        EsbirkaCatalog(sparql_client).fragments(OZ_2026)


def test_error_for_a_version_without_text_admits_the_version_may_have_none(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_rows(FRAGMENTS_QUERY, [])

    with pytest.raises(EmptyVersionError, match="nebo znění v e-Sbírce žádný text nemá"):
        EsbirkaCatalog(sparql_client).fragments(OZ_2026)


def test_fragments_of_a_version_whose_fragments_all_lack_text_raises(
    sparql_client: FakeSparqlClient,
) -> None:
    row_without_text = {
        "node": f"{OZ_2026.iri}/dokument/norma/par_1",
        "hierarchy": "/1/",
        "fragment": "https://e/fragment/1",
        "kind": "https://e/typ-fragmentu/Paragraf",
    }
    sparql_client.respond_with_rows(FRAGMENTS_QUERY, [row_without_text])

    with pytest.raises(EmptyVersionError, match="žádný z 1 fragmentů nemá v e-Sbírce text"):
        EsbirkaCatalog(sparql_client).fragments(OZ_2026)


def test_fragments_returns_document_order_regardless_of_row_order(
    oz_catalog: EsbirkaCatalog,
) -> None:
    fragments = oz_catalog.fragments(OZ_2026)

    keys = [f.key for f in fragments]
    assert len(fragments) == 53
    assert keys == sorted(keys)
    assert fragments[0].kind == "Virtual_Document"
    assert fragments[-1].kind == "PPC"


def test_fragments_orders_sibling_positions_numerically(oz_catalog: EsbirkaCatalog) -> None:
    fragments = oz_catalog.fragments(OZ_2026)

    paths = [f.path.rsplit("/", 1)[-1] for f in fragments if f.kind in {"Paragraf", "Nadpis_nad"}]
    assert paths[-4:] == ["par_30", "frag_7976933", "par_31", "par_32"]


def test_fragments_parses_fragment_fields(oz_catalog: EsbirkaCatalog) -> None:
    by_path = {f.path: f for f in oz_catalog.fragments(OZ_2026)}

    assert by_path["/dokument/norma/cast_1/hlava_1/dil_1/par_3/odst_2/pism_f"] == Fragment(
        path="/dokument/norma/cast_1/hlava_1/dil_1/par_3/odst_2/pism_f",
        key=hier_key("/2/1/2/2/4/2/6/"),
        kind="Pismeno_Lb",
        fragment_id=7976759,
        citation="§ 3 odst. 2 písm. f)",
        text="f) nikomu nelze odepřít, co mu po právu náleží.",
    )


def test_fragments_gives_empty_text_and_citation_when_missing(
    oz_catalog: EsbirkaCatalog,
) -> None:
    root = oz_catalog.fragments(OZ_2026)[0]

    assert (root.path, root.text, root.citation) == ("/dokument", "", "")


def test_fragments_carry_footnote_references_from_markup(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "oz_2026_footnotes_excerpt.json")

    by_path = {f.path: f for f in EsbirkaCatalog(sparql_client).fragments(OZ_2026)}

    assert by_path["/dokument/norma/cast_5/hlava_1/par_3015/frag_7998449"].footnote_refs == ("1",)
    assert by_path["/dokument/poznamkypodcarou/ppc_1"].footnote_refs == ()


def test_parse_hierarchy_supports_dotted_levels() -> None:
    assert parse_hierarchy("/2/1.5/3/") == ((2,), (1, 5), (3,))


def test_fragments_carry_table_header_line_count(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_rows(
        FRAGMENTS_QUERY,
        [
            {
                "node": f"{OZ_2026.iri}/dokument/prilohy/priloha_1/tab_1",
                "hierarchy": "/5/1/2/",
                "kind": "https://opendata.eselpoint.gov.cz/esel-esb/cis-esb-typ-fragmentu/položka/Tabulka",
                "fragment": "https://opendata.eselpoint.gov.cz/esel-esb/právní-akt-fragment/1",
                "text": "<table><tr><th>Látka</th></tr><tr><td>aceton</td></tr></table>",
            }
        ],
    )

    [table] = EsbirkaCatalog(sparql_client).fragments(OZ_2026)

    assert table.header_lines == 1
