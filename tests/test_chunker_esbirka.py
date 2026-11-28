"""
Charakterizační testy chunkeru e-Sbírky.

Zachycují chování prototypu tak, jak je — včetně známých vad, které jsou
v názvu testu označené `known_defect`. Síťové dotazy nahrazuje falešný
endpoint z conftest.py s odpověďmi nahranými ze skutečného SPARQL endpointu.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

import chunker_esbirka
from chunker_esbirka import (
    EsbirkaChunk,
    Fragment,
    HierKey,
    Version,
    build_chunks,
    clean_text,
    fetch_act_citation,
    fetch_fragments,
    fetch_versions,
    pick_version,
    sparql,
)
from conftest import CITATION_QUERY, FRAGMENTS_QUERY, VERSIONS_QUERY, FakeEndpoint

OZ = "sb/2012/89"
OZ_IRI = "https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2012/89"
OZ_2026 = Version(iri=f"{OZ_IRI}/2026-01-01", valid_from="2026-01-01", valid_to="2026-12-31")
TODAY = date(2026, 11, 27)
OZ_BREADCRUMB_ODDIL_1 = (
    "ČÁST PRVNÍ OBECNÁ ČÁST > HLAVA II OSOBY > Díl 2 Fyzické osoby > Oddíl 1 Obecná ustanovení"
)


# ---------------------------------------------------------------------------
# Pomocné konstrukce
# ---------------------------------------------------------------------------


def hier_key(hierarchy: str) -> HierKey:
    return tuple((int(level),) for level in hierarchy.strip("/").split("/") if level)


def fragment(
    hierarchy: str,
    kind: str,
    text: str = "",
    *,
    fragment_id: int = 0,
    path: str = "",
) -> Fragment:
    return Fragment(
        path=path,
        key=hier_key(hierarchy),
        kind=kind,
        fragment_id=fragment_id,
        citation="",
        text=text,
    )


def chunks_of(fragments: list[Fragment]) -> dict[str, EsbirkaChunk]:
    chunks = build_chunks(fragments, OZ_2026, act=OZ, prefix="oz", source="test")
    return {chunk.number: chunk for chunk in chunks}


@pytest.fixture
def oz_chunks(oz_endpoint: FakeEndpoint) -> dict[str, EsbirkaChunk]:
    """Chunky složené z nahraného výřezu občanského zákoníku."""
    return chunks_of(fetch_fragments(OZ_2026))


# ---------------------------------------------------------------------------
# clean_text
# ---------------------------------------------------------------------------


def test_clean_text_removes_label_markup() -> None:
    assert clean_text("<var>(1)</var> Každý má povinnost.") == "(1) Každý má povinnost."


def test_clean_text_keeps_link_text_without_the_link() -> None:
    markup = 've shodě s <a data-odkaz-id="38153409" href="#" class="ext_odkaz">Listinou</a> a'

    assert clean_text(markup) == "ve shodě s Listinou a"


def test_clean_text_keeps_footnote_number() -> None:
    assert clean_text("<var><sup>2</sup>)</var> Nařízení") == "2) Nařízení"


def test_clean_text_turns_line_breaks_into_newlines() -> None:
    assert clean_text("první<br>druhý<br/>třetí<BR />čtvrtý") == "první\ndruhý\ntřetí\nčtvrtý"


def test_clean_text_unescapes_html_entities() -> None:
    assert clean_text("A &amp; B &lt; C") == "A & B < C"


def test_clean_text_collapses_spaces_and_non_breaking_spaces() -> None:
    assert clean_text("  §\xa0 6 \t odst.  1  ") == "§ 6 odst. 1"


def test_clean_text_drops_empty_lines() -> None:
    assert clean_text("první<br><br>  <br>druhý") == "první\ndruhý"


def test_clean_text_of_empty_markup_is_empty() -> None:
    assert clean_text("") == ""


# ---------------------------------------------------------------------------
# Version a Fragment
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2025, 12, 31), False),
        (date(2026, 1, 1), True),
        (date(2026, 12, 31), True),
        (date(2027, 1, 1), False),
    ],
)
def test_version_is_effective_from_first_to_last_day_inclusive(day: date, expected: bool) -> None:
    assert OZ_2026.is_effective_on(day) is expected


def test_version_without_end_is_effective_indefinitely() -> None:
    open_ended = Version(iri="v", valid_from="2027-01-01", valid_to=None)

    assert open_ended.is_effective_on(date(2099, 1, 1))


def test_fragment_is_descendant_of_its_ancestors_only() -> None:
    paragraph = fragment("/2/1/5/", "Paragraf")
    letter = fragment("/2/1/5/2/1/", "Pismeno_Lb")
    sibling = fragment("/2/1/6/", "Paragraf")

    assert letter.is_descendant_of(paragraph)
    assert not paragraph.is_descendant_of(letter)
    assert not paragraph.is_descendant_of(paragraph)
    assert not sibling.is_descendant_of(paragraph)


def test_parse_hierarchy_supports_dotted_levels() -> None:
    assert chunker_esbirka._parse_hierarchy("/2/1.5/3/") == ((2,), (1, 5), (3,))


# ---------------------------------------------------------------------------
# SPARQL klient
# ---------------------------------------------------------------------------


def test_sparql_posts_query_to_endpoint(endpoint: FakeEndpoint) -> None:
    endpoint.respond_with_rows("SELECT", [])

    sparql("SELECT ?x WHERE { ?x ?y ?z }")

    request = endpoint.requests[0]
    assert request.full_url == "https://opendata.eselpoint.gov.cz/sparql"
    assert request.get_method() == "POST"
    assert request.get_header("Accept") == "application/sparql-results+json"
    assert request.get_header("User-agent") == "legal-mcp/0.1"
    assert endpoint.queries == ["SELECT ?x WHERE { ?x ?y ?z }"]


def test_sparql_returns_rows_as_variable_to_value_mappings(endpoint: FakeEndpoint) -> None:
    payload = {
        "results": {
            "bindings": [
                {"a": {"type": "uri", "value": "iri-1"}, "b": {"type": "literal", "value": "x"}},
                {"a": {"type": "uri", "value": "iri-2"}},
            ]
        }
    }
    endpoint.respond("SELECT", json.dumps(payload).encode())

    rows = sparql("SELECT ?a ?b WHERE {}")

    assert rows == [{"a": "iri-1", "b": "x"}, {"a": "iri-2"}]


# ---------------------------------------------------------------------------
# Citace a znění aktu
# ---------------------------------------------------------------------------


def test_fetch_act_citation_returns_citation(oz_endpoint: FakeEndpoint) -> None:
    assert fetch_act_citation(OZ) == "89/2012 Sb."


def test_fetch_act_citation_asks_for_the_act_iri(oz_endpoint: FakeEndpoint) -> None:
    fetch_act_citation(OZ)

    assert f"<{OZ_IRI}>" in oz_endpoint.queries[0]


def test_fetch_act_citation_of_unknown_act_raises(endpoint: FakeEndpoint) -> None:
    endpoint.respond_with_rows(CITATION_QUERY, [])

    with pytest.raises(LookupError, match="sb/1900/1"):
        fetch_act_citation("sb/1900/1")


def test_fetch_versions_returns_all_versions_ordered_by_validity(oz_endpoint: FakeEndpoint) -> None:
    versions = fetch_versions(OZ)

    starts = [version.valid_from for version in versions]
    assert len(versions) == 21
    assert starts == sorted(starts)
    assert versions[-2] == OZ_2026


def test_fetch_versions_leaves_open_ended_version_without_end(oz_endpoint: FakeEndpoint) -> None:
    latest = fetch_versions(OZ)[-1]

    assert latest == Version(iri=f"{OZ_IRI}/2027-01-01", valid_from="2027-01-01", valid_to=None)


def test_fetch_versions_takes_missing_start_from_version_iri(endpoint: FakeEndpoint) -> None:
    endpoint.respond_with_rows(VERSIONS_QUERY, [{"version": f"{OZ_IRI}/2020-07-01"}])

    assert fetch_versions(OZ) == [
        Version(iri=f"{OZ_IRI}/2020-07-01", valid_from="2020-07-01", valid_to=None)
    ]


def test_pick_version_returns_version_effective_on_day(oz_endpoint: FakeEndpoint) -> None:
    assert pick_version(fetch_versions(OZ), TODAY) == OZ_2026


def test_pick_version_returns_future_version_for_future_day(oz_endpoint: FakeEndpoint) -> None:
    picked = pick_version(fetch_versions(OZ), date(2027, 6, 1))

    assert picked.iri == f"{OZ_IRI}/2027-01-01"


def test_pick_version_before_first_version_raises(oz_endpoint: FakeEndpoint) -> None:
    with pytest.raises(LookupError, match="2012-01-01"):
        pick_version(fetch_versions(OZ), date(2012, 1, 1))


def test_pick_version_known_defect_prefers_promulgated_text_over_first_version(
    oz_endpoint: FakeEndpoint,
) -> None:
    """Vyhlášené znění (…/0000-00-00) nemá konec účinnosti a začíná stejný den
    jako první znění, takže pro rok 2012–2013 vyhraje místo znění 2012-03-22."""
    picked = pick_version(fetch_versions(OZ), date(2012, 6, 1))

    assert picked.iri == f"{OZ_IRI}/0000-00-00"


# ---------------------------------------------------------------------------
# Strom fragmentů
# ---------------------------------------------------------------------------


def test_fetch_fragments_asks_for_the_version_iri(oz_endpoint: FakeEndpoint) -> None:
    fetch_fragments(OZ_2026)

    assert f"<{OZ_2026.iri}> s:má-fragment-znění" in oz_endpoint.queries[0]


def test_fetch_fragments_returns_document_order_regardless_of_row_order(
    oz_endpoint: FakeEndpoint,
) -> None:
    fragments = fetch_fragments(OZ_2026)

    keys = [f.key for f in fragments]
    assert len(fragments) == 53
    assert keys == sorted(keys)
    assert fragments[0].kind == "Virtual_Document"
    assert fragments[-1].kind == "PPC"


def test_fetch_fragments_orders_sibling_positions_numerically(oz_endpoint: FakeEndpoint) -> None:
    fragments = fetch_fragments(OZ_2026)

    paths = [f.path.rsplit("/", 1)[-1] for f in fragments if f.kind in {"Paragraf", "Nadpis_nad"}]
    assert paths[-4:] == ["par_30", "frag_7976933", "par_31", "par_32"]


def test_fetch_fragments_parses_fragment_fields(oz_endpoint: FakeEndpoint) -> None:
    by_path = {f.path: f for f in fetch_fragments(OZ_2026)}

    assert by_path["/dokument/norma/cast_1/hlava_1/dil_1/par_3/odst_2/pism_f"] == Fragment(
        path="/dokument/norma/cast_1/hlava_1/dil_1/par_3/odst_2/pism_f",
        key=hier_key("/2/1/2/2/4/2/6/"),
        kind="Pismeno_Lb",
        fragment_id=7976759,
        citation="§ 3 odst. 2 písm. f)",
        text="f) nikomu nelze odepřít, co mu po právu náleží.",
    )


def test_fetch_fragments_gives_empty_text_and_citation_when_missing(
    oz_endpoint: FakeEndpoint,
) -> None:
    root = fetch_fragments(OZ_2026)[0]

    assert (root.path, root.text, root.citation) == ("/dokument", "", "")


# ---------------------------------------------------------------------------
# Skládání chunků — nahraný výřez občanského zákoníku
# ---------------------------------------------------------------------------


def test_build_chunks_makes_one_chunk_per_paragraph(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    assert list(oz_chunks) == ["1", "2", "3", "30", "31", "32"]


def test_chunk_text_lists_descendants_in_document_order(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    labels = [line.split(" ", 1)[0] for line in oz_chunks["3"].text.split("\n")]

    assert labels == ["(1)", "(2)", "a)", "b)", "c)", "d)", "e)", "f)", "(3)"]


def test_chunk_text_excludes_paragraph_label_and_heading(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].text.startswith("(1) Plně svéprávným se člověk stává zletilostí.")
    assert "Zletilost\n" not in oz_chunks["30"].text


def test_chunk_text_is_free_of_markup(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    assert "ve shodě s Listinou základních práv a svobod a ústavním" in oz_chunks["2"].text
    assert all("<" not in chunk.text for chunk in oz_chunks.values())


def test_chunk_heading_is_the_heading_below_the_paragraph(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].heading == "Zletilost"
    assert oz_chunks["1"].heading == ""


def test_chunk_breadcrumb_joins_structural_ancestors_with_their_names(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].breadcrumb == OZ_BREADCRUMB_ODDIL_1


def test_group_heading_applies_to_following_paragraphs_only(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].group_heading == ""
    assert oz_chunks["31"].group_heading == "Nezletilí"
    assert oz_chunks["32"].group_heading == "Nezletilí"


def test_last_chunk_excludes_signatures_and_footnotes(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    assert "v. r." not in oz_chunks["32"].text
    assert "Nařízení Evropského parlamentu" not in oz_chunks["32"].text


def test_chunk_carries_identification_of_paragraph_and_version(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    chunk = oz_chunks["30"]

    assert chunk.id == "oz_§_30"
    assert chunk.act == OZ
    assert chunk.citation == "§ 30"
    assert chunk.source == "test"
    assert chunk.eli == (
        "/eli/cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_2/dil_2/oddil_1/par_30"
    )
    assert (chunk.valid_from, chunk.valid_to) == ("2026-01-01", "2026-12-31")


def test_chunk_fragment_ids_start_with_paragraph_and_skip_heading(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].fragment_ids == [7976925, 7976929, 7976931]


def test_chunk_char_count_is_text_length(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    assert oz_chunks["31"].char_count == len(oz_chunks["31"].text) == 172


def test_embed_text_puts_breadcrumb_group_heading_and_label_before_text(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    chunk = oz_chunks["31"]

    assert chunk.to_embed_text() == f"{OZ_BREADCRUMB_ODDIL_1}\nNezletilí\n§ 31\n{chunk.text}"


def test_embed_text_label_includes_paragraph_heading(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    chunk = oz_chunks["30"]

    assert chunk.to_embed_text() == f"{OZ_BREADCRUMB_ODDIL_1}\n§ 30 – Zletilost\n{chunk.text}"


def test_content_hash_is_sha256_of_embed_text(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    chunk = oz_chunks["30"]

    assert chunk.content_hash == hashlib.sha256(chunk.to_embed_text().encode()).hexdigest()
    assert chunk.content_hash == "81e1d9dba00af094325c3710f5d5290a95d2e02ce07820e4c52e79b0ddb57462"


# ---------------------------------------------------------------------------
# Skládání chunků — pravidla mimo nahraný výřez
# ---------------------------------------------------------------------------


def test_group_heading_ends_at_paragraph_with_its_own_heading() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Oddil", "Oddíl 1"),
            fragment("/1/1/", "Nadpis_nad", "Skupina"),
            fragment("/1/2/", "Paragraf", "§ 1"),
            fragment("/1/3/", "Paragraf", "§ 2"),
            fragment("/1/3/1/", "Nadpis_pod", "Vlastní nadpis"),
            fragment("/1/4/", "Paragraf", "§ 3"),
        ]
    )

    assert [chunks[n].group_heading for n in ("1", "2", "3")] == ["Skupina", "", ""]


def test_group_heading_ends_at_next_structural_element() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Dil", "Díl 1"),
            fragment("/1/1/", "Nadpis_nad", "Skupina"),
            fragment("/1/2/", "Paragraf", "§ 1"),
            fragment("/1/3/", "Oddil", "Oddíl 1"),
            fragment("/1/3/1/", "Paragraf", "§ 2"),
        ]
    )

    assert [chunks[n].group_heading for n in ("1", "2")] == ["Skupina", ""]


def test_group_heading_is_replaced_by_the_next_group_heading() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Oddil", "Oddíl 1"),
            fragment("/1/1/", "Nadpis_nad", "První"),
            fragment("/1/2/", "Paragraf", "§ 1"),
            fragment("/1/3/", "Nadpis_nad", "Druhá"),
            fragment("/1/4/", "Paragraf", "§ 2"),
        ]
    )

    assert [chunks[n].group_heading for n in ("1", "2")] == ["První", "Druhá"]


def test_group_heading_does_not_reach_into_nested_container() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Dil", "Díl 1"),
            fragment("/1/1/", "Nadpis_nad", "Skupina"),
            fragment("/1/2/", "Block_Prechodne_Ustanoveni_Nov"),
            fragment("/1/2/1/", "Paragraf", "§ 1"),
        ]
    )

    assert chunks["1"].group_heading == ""


def test_breadcrumb_skips_ancestors_that_are_not_structural() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Virtual_Norma"),
            fragment("/1/1/", "Dil", "Díl 1"),
            fragment("/1/1/1/", "Nadpis_pod", "Přechodná ustanovení"),
            fragment("/1/1/2/", "Block_Prechodne_Ustanoveni_Nov"),
            fragment("/1/1/2/1/", "Paragraf", "§ 1"),
        ]
    )

    assert chunks["1"].breadcrumb == "Díl 1 Přechodná ustanovení"


def test_breadcrumb_uses_bare_label_for_unnamed_structural_element() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Cast", "ČÁST PRVNÍ"),
            fragment("/1/1/", "Hlava", "HLAVA I"),
            fragment("/1/1/1/", "Nadpis_pod", "Úvod"),
            fragment("/1/1/2/", "Paragraf", "§ 1"),
        ]
    )

    assert chunks["1"].breadcrumb == "ČÁST PRVNÍ > HLAVA I Úvod"


def test_structural_element_is_named_by_its_first_heading() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Hlava", "HLAVA I"),
            fragment("/1/1/", "Nadpis_pod", "První název"),
            fragment("/1/2/", "Nadpis_pod", "Druhý název"),
            fragment("/1/3/", "Paragraf", "§ 1"),
        ]
    )

    assert chunks["1"].breadcrumb == "HLAVA I První název"


def test_heading_nested_deeper_in_paragraph_is_neither_heading_nor_text() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Paragraf", "§ 1"),
            fragment("/1/1/", "Odstavec_Dc", "(1) Text."),
            fragment("/1/1/1/", "Nadpis_pod", "Vnořený nadpis"),
        ]
    )

    assert chunks["1"].heading == ""
    assert chunks["1"].text == "(1) Text."


def test_paragraph_outside_any_structural_element_has_empty_breadcrumb() -> None:
    chunks = chunks_of(
        [fragment("/1/", "Paragraf", "§ 1"), fragment("/1/1/", "Odstavec_Dc", "Text.")]
    )

    assert chunks["1"].breadcrumb == ""
    assert chunks["1"].text == "Text."


def test_fragments_without_text_are_left_out_of_text_and_fragment_ids() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Paragraf", "§ 1", fragment_id=10),
            fragment("/1/1/", "Block_Ucinnostni_Ustanoveni", fragment_id=11),
            fragment("/1/1/1/", "Odstavec_Dc", "Tento zákon nabývá účinnosti.", fragment_id=12),
        ]
    )

    assert chunks["1"].text == "Tento zákon nabývá účinnosti."
    assert chunks["1"].fragment_ids == [10, 12]


def test_paragraph_number_keeps_letter_suffix() -> None:
    chunks = chunks_of([fragment("/1/", "Paragraf", "§ 1024a")])

    assert chunks["1024a"].id == "oz_§_1024a"


def test_paragraph_number_falls_back_to_path_when_label_has_none() -> None:
    chunks = chunks_of([fragment("/1/", "Paragraf", "", path="/dokument/norma/par_7b")])

    assert list(chunks) == ["7b"]


def test_build_chunks_ignores_fragments_outside_paragraphs() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Prefix_Title", "občanský zákoník"),
            fragment("/2/", "Postfix", "Klaus v. r."),
        ]
    )

    assert chunks == {}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def run_cli(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr("sys.argv", ["chunker_esbirka.py", *arguments])
    chunker_esbirka.main()


def test_cli_writes_chunks_with_embed_text(
    oz_endpoint: FakeEndpoint, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "oz.json"

    run_cli(monkeypatch, OZ, "--prefix", "oz", "--date", "2026-11-27", "--output", str(output))

    written = json.loads(output.read_text(encoding="utf-8"))
    assert [chunk["number"] for chunk in written] == ["1", "2", "3", "30", "31", "32"]
    assert written[3]["source"] == "e-Sbírka sb/2012/89/2026-01-01"
    assert written[3]["embed_text"].startswith(f"{OZ_BREADCRUMB_ODDIL_1}\n§ 30 – Zletilost\n")
    assert set(written[3]) == {
        "id",
        "number",
        "heading",
        "text",
        "breadcrumb",
        "source",
        "char_count",
        "eli",
        "act",
        "citation",
        "group_heading",
        "valid_from",
        "valid_to",
        "fragment_ids",
        "content_hash",
        "embed_text",
    }


def test_cli_reports_act_version_and_counts(
    oz_endpoint: FakeEndpoint,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_cli(
        monkeypatch, OZ, "--prefix", "oz", "--date", "2026-11-27", "-o", str(tmp_path / "o.json")
    )

    printed = capsys.readouterr().out
    assert "Akt: 89/2012 Sb. (21 znění)" in printed
    assert "Znění: 2026-01-01 – 2026-12-31" in printed
    assert "Fragmentů: 53" in printed
    assert "Nalezeno §: 6" in printed
    assert "S nadpisem: 1 (16 %)" in printed
    assert "Se skupinovým nadpisem: 2" in printed


def test_cli_fetches_version_effective_on_given_date(
    oz_endpoint: FakeEndpoint, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_cli(
        monkeypatch, OZ, "--prefix", "oz", "--date", "2027-06-01", "-o", str(tmp_path / "o.json")
    )

    fragments_query = next(q for q in oz_endpoint.queries if FRAGMENTS_QUERY in q)
    assert f"<{OZ_IRI}/2027-01-01>" in fragments_query


def test_cli_names_default_output_after_the_act(
    oz_endpoint: FakeEndpoint, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    run_cli(monkeypatch, "/sb/2012/89/", "--prefix", "oz", "--date", "2026-11-27")

    assert (tmp_path / "esbirka_sb_2012_89_chunks.json").exists()


def test_cli_exits_with_error_for_unknown_act(
    endpoint: FakeEndpoint, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    endpoint.respond_with_rows(CITATION_QUERY, [])

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, "sb/1900/1", "--prefix", "x")

    assert exit_info.value.code == 1
    assert "Chyba: Akt 'sb/1900/1' v e-Sbírce nenalezen." in capsys.readouterr().err


def test_cli_exits_with_error_when_no_version_is_effective(
    oz_endpoint: FakeEndpoint, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, OZ, "--prefix", "oz", "--date", "2012-01-01")

    assert exit_info.value.code == 1
    assert "K datu 2012-01-01 není účinné žádné znění." in capsys.readouterr().err
