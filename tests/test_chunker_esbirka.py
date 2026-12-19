"""
Charakterizační testy chunkeru e-Sbírky.

Zachycují chování prototypu tak, jak je — včetně známých vad, které jsou
v názvu testu označené `known_defect`. Katalog e-Sbírky dostává falešný
SPARQL klient z conftest.py s odpověďmi nahranými ze skutečného endpointu.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import chunker_esbirka
from chunk import DuplicateChunkIdError
from chunk_file import read_chunk_file
from chunker_esbirka import build_chunks
from conftest import (
    CITATION_QUERY,
    FRAGMENTS_QUERY,
    OZ,
    OZ_2026,
    OZ_ACT,
    OZ_ACT_VERSION,
    OZ_IRI,
    TODAY,
    VERSIONS_QUERY,
    FakeSparqlClient,
    fragment,
)
from esbirka_catalog import EsbirkaCatalog
from esbirka_corrections import Correction, Expectation, Operation
from esbirka_model import EsbirkaChunk, Fragment, Version
from law_model import Division
from unit_splitting import MAX_CHUNK_CHARS

OZ_BREADCRUMB_ODDIL_1 = (
    "ČÁST PRVNÍ OBECNÁ ČÁST > HLAVA II OSOBY > Díl 2 Fyzické osoby > Oddíl 1 Obecná ustanovení"
)


# ---------------------------------------------------------------------------
# Pomocné konstrukce
# ---------------------------------------------------------------------------


def chunks_of(fragments: list[Fragment]) -> dict[str, EsbirkaChunk]:
    chunks = build_chunks(fragments, OZ_2026, act=OZ, source="test")
    return {chunk.number: chunk for chunk in chunks}


@pytest.fixture
def oz_chunks(oz_catalog: EsbirkaCatalog) -> dict[str, EsbirkaChunk]:
    """Chunky složené z nahraného výřezu občanského zákoníku."""
    return chunks_of(oz_catalog.fragments(OZ_2026))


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

    assert chunk.act == OZ
    assert chunk.citation == "§ 30"
    assert chunk.source == "test"
    assert chunk.eli == (
        "/eli/cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_2/dil_2/oddil_1/par_30"
    )
    assert (chunk.valid_from, chunk.valid_to) == ("2026-01-01", "2026-12-31")


def test_chunk_id_is_the_version_and_the_node_path_of_the_unit(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].id == (
        "cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_2/dil_2/oddil_1/par_30"
    )


def test_build_chunks_rejects_units_sharing_a_node_path() -> None:
    same_path = "/dokument/norma/par_1"
    fragments = [
        fragment("/1/", "Paragraf", "§ 1", path=same_path),
        fragment("/2/", "Paragraf", "§ 1", path=same_path),
    ]

    with pytest.raises(
        DuplicateChunkIdError, match="cz/sb/2012/89/2026-01-01/dokument/norma/par_1"
    ):
        chunks_of(fragments)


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


def test_own_heading_becomes_group_heading_of_following_paragraphs_without_heading() -> None:
    """OZ „Sídlo“ je vlastní nadpis § 136, věcně ale patří i k § 137."""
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

    assert [(chunks[n].heading, chunks[n].group_heading) for n in ("1", "2", "3")] == [
        ("", "Skupina"),
        ("Vlastní nadpis", ""),
        ("", "Vlastní nadpis"),
    ]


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


def test_chunk_lists_its_structural_ancestors_as_divisions() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Cast", "ČÁST PRVNÍ"),
            fragment("/1/1/", "Hlava", "HLAVA I"),
            fragment("/1/1/1/", "Nadpis_pod", "Úvod"),
            fragment("/1/1/2/", "Odstavec_Dc", "Mimo paragraf."),
            fragment("/1/1/3/", "Paragraf", "§ 1"),
        ]
    )

    assert chunks["1"].divisions == [
        Division(path="/uzel/1", label="ČÁST PRVNÍ", heading=""),
        Division(path="/uzel/1/1", label="HLAVA I", heading="Úvod"),
    ]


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

    assert chunks["1024a"].label == "§ 1024a"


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
# Poznámky pod čarou
# ---------------------------------------------------------------------------


@pytest.fixture
def oz_footnote_chunks(sparql_client: FakeSparqlClient) -> dict[str, EsbirkaChunk]:
    """Chunky z nahraného výřezu OZ s § 2544a a § 3015, které odkazují na poznámky."""
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "oz_2026_footnotes_excerpt.json")
    return chunks_of(EsbirkaCatalog(sparql_client).fragments(OZ_2026))


def test_chunk_footnotes_hold_texts_of_referenced_footnotes(
    oz_footnote_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert [note[:30] for note in oz_footnote_chunks["3015"].footnotes] == [
        "1) Směrnice Rady 85/374/EHS ze"
    ]
    assert oz_footnote_chunks["2544a"].footnotes[0].startswith("2) Nařízení Evropského parlamentu")


def test_footnotes_are_not_chunks_of_their_own(
    oz_footnote_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert list(oz_footnote_chunks) == ["2544a", "3015"]


def test_chunk_without_footnote_references_has_no_footnotes(
    oz_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert oz_chunks["30"].footnotes == []


def test_chunk_lists_each_footnote_once_in_order_of_first_reference() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Paragraf", "§ 1"),
            fragment("/1/1/", "Odstavec_Dc", "(1) A2) B1)", footnote_refs=("2", "1")),
            fragment("/1/2/", "Odstavec_Dc", "(2) C2)", footnote_refs=("2",)),
            fragment("/2/", "Virtual_PPC"),
            fragment("/2/1/", "PPC", "1) První.", path="/dokument/poznamkypodcarou/ppc_1"),
            fragment("/2/2/", "PPC", "2) Druhá.", path="/dokument/poznamkypodcarou/ppc_2"),
        ]
    )

    assert chunks["1"].footnotes == ["2) Druhá.", "1) První."]


def test_reference_to_missing_footnote_is_ignored() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Paragraf", "§ 1"),
            fragment("/1/1/", "Odstavec_Dc", "Text9)", footnote_refs=("9",)),
        ]
    )

    assert chunks["1"].footnotes == []


def test_embed_text_ends_with_referenced_footnotes(
    oz_footnote_chunks: dict[str, EsbirkaChunk],
) -> None:
    chunk = oz_footnote_chunks["3015"]

    assert chunk.to_embed_text().endswith(
        f"{chunk.text}\nPoznámky pod čarou:\n{chunk.footnotes[0]}"
    )


# ---------------------------------------------------------------------------
# Články, preambule a přílohy — nahrané výřezy Ústavy, smlouvy a zákona o DPH
# ---------------------------------------------------------------------------

USTAVA_2026 = Version(
    iri="https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/1993/1/2026-01-01",
    valid_from="2026-01-01",
    valid_to=None,
)
TREATY = Version(
    iri="https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sm/2000/1/0000-00-00",
    valid_from="2000-01-05",
    valid_to=None,
)
DPH_2026 = Version(
    iri="https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2004/235/2026-01-01",
    valid_from="2026-01-01",
    valid_to=None,
)
TREATY_TITLE = (
    "DOHODA mezi vládou České republiky a vládou Tuniské republiky o zrušení vízové "
    "povinnosti pro držitele diplomatických a služebních pasů České republiky a pro "
    "držitele diplomatických a zvláštních pasů Tuniské republiky"
)


def recorded_chunks(
    client: FakeSparqlClient, file_name: str, version: Version
) -> dict[str, EsbirkaChunk]:
    client.respond_with_recording(FRAGMENTS_QUERY, file_name)
    chunks = build_chunks(
        EsbirkaCatalog(client).fragments(version), version, act="a", source="test"
    )
    return {chunk.number: chunk for chunk in chunks}


@pytest.fixture
def ustava_chunks(sparql_client: FakeSparqlClient) -> dict[str, EsbirkaChunk]:
    """Chunky z výřezu Ústavy: preambule, Čl. 1 a Čl. 10a v hlavě první."""
    return recorded_chunks(sparql_client, "ustava_2026_fragments_excerpt.json", USTAVA_2026)


@pytest.fixture
def treaty_chunks(sparql_client: FakeSparqlClient) -> dict[str, EsbirkaChunk]:
    """Chunky celé dohody 1/2000 Sb. m. s., jejíž text je v příloze sdělení."""
    return recorded_chunks(sparql_client, "sm_2000_1_fragments.json", TREATY)


@pytest.fixture
def dph_chunks(sparql_client: FakeSparqlClient) -> dict[str, EsbirkaChunk]:
    """Chunky z výřezu zákona o DPH: přílohy č. 1 a 2."""
    return recorded_chunks(sparql_client, "dph_2026_attachments_excerpt.json", DPH_2026)


def test_articles_are_chunks_of_their_own(ustava_chunks: dict[str, EsbirkaChunk]) -> None:
    assert list(ustava_chunks) == ["preambule", "1", "10a"]


def test_article_chunk_is_labelled_and_identified_as_article(
    ustava_chunks: dict[str, EsbirkaChunk],
) -> None:
    article = ustava_chunks["10a"]

    assert (article.unit, article.label) == ("clanek", "Čl. 10a")
    assert article.id == "cz/sb/1993/1/2026-01-01/dokument/norma/hlava_1/cl_10a"
    assert article.breadcrumb == "HLAVA PRVNÍ ZÁKLADNÍ USTANOVENÍ"
    assert article.text.startswith("(1) Mezinárodní smlouvou mohou být některé pravomoci")


def test_embed_text_uses_the_unit_label(ustava_chunks: dict[str, EsbirkaChunk]) -> None:
    article = ustava_chunks["1"]

    assert article.to_embed_text() == f"HLAVA PRVNÍ ZÁKLADNÍ USTANOVENÍ\nČl. 1\n{article.text}"


def test_paragraph_chunk_is_labelled_with_section_sign(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    assert (oz_chunks["30"].unit, oz_chunks["30"].label) == ("paragraf", "§ 30")


def test_preamble_is_one_chunk_of_all_its_lines(ustava_chunks: dict[str, EsbirkaChunk]) -> None:
    preamble = ustava_chunks["preambule"]

    assert (preamble.unit, preamble.label) == ("preambule", "Preambule")
    assert preamble.id == "cz/sb/1993/1/2026-01-01/dokument/prefix/frag_2624035"
    assert preamble.text.split("\n")[2] == (
        "My, občané České republiky v Čechách, na Moravě a ve Slezsku,"
    )
    assert preamble.text.endswith("přijímáme tuto Ústavu České republiky")
    assert len(preamble.fragment_ids) == 10


def test_treaty_articles_are_numbered_from_article_heading(
    treaty_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert list(treaty_chunks) == ["preambule", "1", "2", "3", "4", "5", "6", "7", "8"]
    assert treaty_chunks["8"].text.startswith("Tato dohoda vstoupí v platnost")


def test_treaty_title_is_the_breadcrumb_of_its_articles(
    treaty_chunks: dict[str, EsbirkaChunk],
) -> None:
    assert treaty_chunks["1"].breadcrumb == TREATY_TITLE
    assert treaty_chunks["preambule"].breadcrumb == TREATY_TITLE


def test_treaty_signatures_are_left_out(treaty_chunks: dict[str, EsbirkaChunk]) -> None:
    assert all("Martin Palouš" not in chunk.text for chunk in treaty_chunks.values())


def test_attachment_is_one_chunk_named_by_its_header(dph_chunks: dict[str, EsbirkaChunk]) -> None:
    attachment = dph_chunks["2"]

    assert list(dph_chunks) == ["1", "2"]
    assert (attachment.unit, attachment.label) == ("priloha", "Příloha č. 2")
    assert attachment.id == "cz/sb/2004/235/2026-01-01/dokument/prilohy/priloha_2"
    assert attachment.heading == "Seznam služeb podléhajících snížené sazbě daně"
    assert attachment.citation == "Příloha č. 2"


def test_attachment_text_holds_all_its_content_but_header_and_heading(
    dph_chunks: dict[str, EsbirkaChunk],
) -> None:
    first, second = dph_chunks["1"], dph_chunks["2"]

    assert first.heading == ""
    assert first.text.startswith("Seznam plnění")
    assert first.text.split("\n")[1] == "1. Dodání vody, plynu, tepla, chladu a elektřiny."
    assert "Příloha č." not in second.text
    assert second.text.startswith("CZ-CPA | Popis služby\n36.00.2 | Úprava a rozvod vody")


def test_attachment_heading_is_the_title_right_below_its_header() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Virtual_Prilohy"),
            fragment("/1/1/", "Block_Priloha"),
            fragment(
                "/1/1/1/", "Hlavicka_priloha", "Příloha č. 2", path="/dokument/prilohy/priloha_2"
            ),
            fragment("/1/1/1/1/", "Nadpis_nad", "Chemické látky"),
            fragment("/1/1/1/2/", "Cast", "Část A"),
            fragment("/1/1/1/2/1/", "Nadpis", "Tabulka č. 1:"),
            fragment("/1/1/1/2/2/", "Tabulka", "Látka | PEL"),
        ]
    )

    assert chunks["2"].heading == "Chemické látky"
    assert chunks["2"].text == "Část A\nTabulka č. 1:\nLátka | PEL"


def test_attachment_without_header_is_numbered_by_its_order_among_attachments() -> None:
    chunks = build_chunks(
        [
            fragment("/1/", "Paragraf", "§ 1", path="/dokument/norma/par_1"),
            fragment("/1/1/", "Odstavec_Dc", "Text paragrafu."),
            fragment("/2/", "Paragraf", "§ 2", path="/dokument/norma/par_2"),
            fragment("/2/1/", "Odstavec_Dc", "Text paragrafu."),
            fragment("/3/", "Block_Priloha", path="/dokument/prilohy/frag_1"),
            fragment("/3/1/", "Odstavec_Dc", "První příloha."),
            fragment("/4/", "Block_Priloha", path="/dokument/prilohy/frag_2"),
            fragment("/4/1/", "Odstavec_Dc", "Druhá příloha."),
        ],
        OZ_2026,
        act=OZ,
        source="test",
    )

    assert [(chunk.unit, chunk.number) for chunk in chunks] == [
        ("paragraf", "1"),
        ("paragraf", "2"),
        ("priloha", "1"),
        ("priloha", "2"),
    ]


def test_attachment_without_header_skips_the_numbers_of_headed_attachments() -> None:
    chunks = build_chunks(
        [
            fragment("/1/", "Block_Priloha", path="/dokument/prilohy/frag_1"),
            fragment("/1/1/", "Odstavec_Dc", "Překlad rezoluce."),
            fragment("/2/", "Block_Priloha"),
            fragment(
                "/2/1/", "Hlavicka_priloha", "Příloha č. 1", path="/dokument/prilohy/priloha_1"
            ),
            fragment("/2/2/", "Odstavec_Dc", "Druhy netopýrů."),
            fragment("/3/", "Block_Priloha", path="/dokument/prilohy/frag_2"),
            fragment("/3/1/", "Odstavec_Dc", "Závěrečný akt."),
        ],
        OZ_2026,
        act=OZ,
        source="test",
    )

    assert [(chunk.number, chunk.text) for chunk in chunks] == [
        ("2", "Překlad rezoluce."),
        ("1", "Druhy netopýrů."),
        ("3", "Závěrečný akt."),
    ]


def test_numbered_point_of_a_chapter_is_a_unit_with_its_nested_points() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Kapitola", "KAPITOLA 1.1", path="/dokument/prilohy/cast_1/frag_10"),
            fragment(
                "/1/1/", "Bod_Dd", "1.1.3 Vynětí z platnosti", path="/dokument/prilohy/cast_1/bod_3"
            ),
            fragment("/1/1/1/", "Bod_Dd", "1.1.3.6 Vynětí pro malá množství"),
            fragment("/1/1/1/1/", "Odstavec_Dc", "Ustanovení ADR se nevztahují na:"),
        ]
    )

    assert (chunks["1.1.3"].unit, chunks["1.1.3"].label, chunks["1.1.3"].heading) == (
        "bod",
        "Bod 1.1.3",
        "Vynětí z platnosti",
    )
    assert chunks["1.1.3"].text == (
        "1.1.3.6 Vynětí pro malá množství\nUstanovení ADR se nevztahují na:"
    )


def test_point_numbered_without_dots_is_not_a_unit_of_its_own() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Paragraf", "§ 1", path="/dokument/norma/par_1"),
            fragment("/1/1/", "Odstavec_Dc", "Text paragrafu."),
            fragment("/2/", "Kapitola", "Kapitola první", path="/dokument/prilohy/frag_10"),
            fragment(
                "/2/1/",
                "Bod_Dd",
                "1. Obě strany si poskytnou výhody.",
                path="/dokument/prilohy/bod_1",
            ),
        ]
    )

    assert list(chunks) == ["1"]


def test_chapter_is_a_division_named_in_the_breadcrumb() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Cast", "ČÁST 1", path="/dokument/prilohy/cast_1"),
            fragment("/1/1/", "Kapitola", "KAPITOLA 1.1", path="/dokument/prilohy/cast_1/frag_10"),
            fragment("/1/1/1/", "Nadpis_pod", "ROZSAH A POUŽITÍ"),
            fragment("/1/1/2/", "Bod_Dd", "1.1.1 Struktura", path="/dokument/prilohy/cast_1/bod_1"),
            fragment("/1/1/2/1/", "Odstavec_Dc", "Přílohy A a B jsou rozděleny do devíti částí."),
        ]
    )

    assert chunks["1.1.1"].breadcrumb == "ČÁST 1 > KAPITOLA 1.1 ROZSAH A POUŽITÍ"


def test_treaty_without_a_heading_of_its_own_is_named_by_its_attachment_header() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Block_Priloha_Norma", path="/dokument/prilohy/frag_1"),
            fragment("/1/1/", "Hlavicka_priloha", "PŘÍLOHA A", path="/dokument/prilohy/priloha_A"),
            fragment("/1/1/1/", "Nadpis", "VŠEOBECNÁ USTANOVENÍ"),
            fragment("/1/1/2/", "Cast", "ČÁST 1", path="/dokument/prilohy/priloha_A/cast_1"),
            fragment("/1/1/2/1/", "Kapitola", "KAPITOLA 1.1"),
            fragment("/1/1/2/1/1/", "Bod_Dd", "1.1.1 Struktura"),
            fragment("/1/1/2/1/1/1/", "Odstavec_Dc", "Přílohy A a B jsou rozděleny do částí."),
        ]
    )

    assert chunks["1.1.1"].breadcrumb == ("PŘÍLOHA A VŠEOBECNÁ USTANOVENÍ > ČÁST 1 > KAPITOLA 1.1")


def test_article_of_a_treaty_in_capitals_is_an_article() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "ClanekMS", "ČLÁNEK 3", path="/dokument/prilohy/priloha_1/cl_3"),
            fragment("/1/1/", "Odstavec_Dc", "Smlouva se vztahuje na daně z příjmů."),
        ]
    )

    assert (chunks["3"].unit, chunks["3"].label, chunks["3"].text) == (
        "clanek",
        "Čl. 3",
        "Smlouva se vztahuje na daně z příjmů.",
    )


def test_loose_attachment_is_an_attachment_named_by_its_header() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Virtual_Prilohy"),
            fragment("/1/1/", "Block_Priloha_Rozvolnena"),
            fragment(
                "/1/1/1/", "Hlavicka_priloha", "Příloha č. 1", path="/dokument/prilohy/priloha_1"
            ),
            fragment("/1/1/1/1/", "Nadpis", "Seznam stanic"),
            fragment("/1/1/1/2/", "Odstavec_Dc", "Praha, Brno."),
        ]
    )

    assert (chunks["1"].label, chunks["1"].heading, chunks["1"].text) == (
        "Příloha č. 1",
        "Seznam stanic",
        "Praha, Brno.",
    )


def test_preamble_ends_before_the_articles_nested_in_it() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Preambule", "Smluvní strany se dohodly takto:"),
            fragment("/1/1/", "Oddil", "ODDÍL I.", path="/dokument/prilohy/oddil_1"),
            fragment("/1/1/1/", "Clanek", "Článek 1.", path="/dokument/prilohy/oddil_1/cl_1"),
            fragment("/1/1/1/1/", "Bod_Dd", "1. Hranice lze přecházet."),
        ]
    )

    assert chunks["preambule"].text == "Smluvní strany se dohodly takto:"
    assert (chunks["1"].text, chunks["1"].breadcrumb) == ("1. Hranice lze přecházet.", "ODDÍL I.")


def test_preamble_keeps_a_nested_chapter_without_units() -> None:
    chunks = chunks_of(
        [
            fragment("/1/", "Preambule", "Vysoké smluvní strany se dohodly takto:"),
            fragment("/1/1/", "Kapitola", "Kapitola I.", path="/dokument/norma/frag_10"),
            fragment("/1/1/1/", "Bod_Dd", "1. S příslušníky obou stran bude zacházeno stejně."),
            fragment("/2/", "Paragraf", "§ 1", path="/dokument/norma/par_1"),
            fragment("/2/1/", "Odstavec_Dc", "Úmluva nabývá účinnosti dnem vyhlášení."),
        ]
    )

    assert chunks["preambule"].text == (
        "Vysoké smluvní strany se dohodly takto:\n"
        "Kapitola I.\n"
        "1. S příslušníky obou stran bude zacházeno stejně."
    )


SDELENI = [
    fragment("/1/", "Virtual_Document", path="/dokument", fragment_id=5),
    fragment("/1/1/", "Virtual_Prefix", path="/dokument/prefix"),
    fragment("/1/1/1/", "Prefix_Number", "10"),
    fragment("/1/1/2/", "Prefix_Type", "SDĚLENÍ"),
    fragment("/1/1/3/", "Prefix_Title", "o výpovědi Ujednání"),
    fragment("/1/2/", "Virtual_Norma", path="/dokument/norma"),
    fragment(
        "/1/2/1/",
        "Odstavec_Dc",
        "Ministerstvo sděluje, že Ujednání bylo vypovězeno.",
        fragment_id=7,
    ),
    fragment(
        "/1/2/2/", "Odstavec_Dc", "Ujednání pozbylo platnosti dnem 1. 1. 2000.", fragment_id=8
    ),
    fragment("/1/3/", "Virtual_Postfix", path="/dokument/postfix"),
    fragment("/1/3/1/", "Postfix", "Ministr: v. r."),
]


def test_version_without_units_is_one_unit_of_its_whole_text() -> None:
    [chunk] = build_chunks(SDELENI, OZ_2026, act=OZ, source="test")

    assert (chunk.unit, chunk.number, chunk.label) == ("cely_text", "cely_text", "Celý text")
    assert chunk.text == (
        "Ministerstvo sděluje, že Ujednání bylo vypovězeno.\n"
        "Ujednání pozbylo platnosti dnem 1. 1. 2000."
    )
    assert chunk.fragment_ids == [5, 7, 8]  # dokument, pak jeho text


def test_whole_text_chunk_is_identified_by_the_version_document() -> None:
    [chunk] = build_chunks(SDELENI, OZ_2026, act=OZ, source="test")

    assert chunk.id == "cz/sb/2012/89/2026-01-01/dokument"
    assert chunk.eli.endswith("/eli/cz/sb/2012/89/2026-01-01/dokument")


def test_whole_text_leaves_out_the_author_named_in_the_heading() -> None:
    sdeleni = [
        *SDELENI[:5],
        fragment("/1/1/4/", "Prefix_Author", "Ministerstva zahraničních věcí"),
        *SDELENI[5:],
    ]

    [chunk] = build_chunks(sdeleni, OZ_2026, act=OZ, source="test")

    assert chunk.text.startswith("Ministerstvo sděluje")


def test_whole_text_keeps_the_text_an_old_act_has_in_its_heading_part() -> None:
    chunks = build_chunks(
        [
            fragment("/1/", "Virtual_Prefix", path="/dokument/prefix"),
            fragment("/1/1/", "Prefix_Author", "Ministerstvo zahraničních věcí"),
            fragment("/1/2/", "Odstavec_Dc", "oznamuje, že byl podepsán Protokol."),
        ],
        OZ_2026,
        act=OZ,
        source="test",
    )

    assert [chunk.text for chunk in chunks] == ["oznamuje, že byl podepsán Protokol."]


def test_version_with_only_its_enacting_formula_has_no_whole_text() -> None:
    chunks = build_chunks(
        [
            fragment("/1/", "Virtual_Prefix", path="/dokument/prefix"),
            fragment("/1/1/", "Prefix", "Národní shromáždění usneslo se na tomto zákoně:"),
            fragment("/2/", "Virtual_Norma", path="/dokument/norma"),
        ],
        OZ_2026,
        act=OZ,
        source="test",
    )

    assert chunks == []


def test_version_with_units_has_no_whole_text() -> None:
    chunks = build_chunks(
        [*SDELENI, fragment("/1/4/", "Paragraf", "§ 1", path="/dokument/norma/par_1")],
        OZ_2026,
        act=OZ,
        source="test",
    )

    assert [chunk.unit for chunk in chunks] == ["paragraf"]


def test_long_whole_text_is_split_into_parts() -> None:
    chunks = build_chunks(SDELENI, OZ_2026, act=OZ, source="test", max_chars=70)

    assert [(chunk.part, chunk.part_count) for chunk in chunks] == [(1, 2), (2, 2)]


# ---------------------------------------------------------------------------
# Dělení dlouhých jednotek
# ---------------------------------------------------------------------------

LONG_PARAGRAPH_LIMIT = 100


def long_paragraph_chunks() -> list[EsbirkaChunk]:
    """§ 5 se dvěma odstavci po 64 znacích; s nadpisy se do limitu 100 vejde jen jeden."""
    fragments = [
        fragment("/1/", "Dil", "Díl 1"),
        fragment("/1/1/", "Paragraf", "§ 5", fragment_id=1),
        fragment("/1/1/1/", "Nadpis_pod", "Nadpis"),
        fragment("/1/1/2/", "Odstavec_Dc", "(1) " + "a" * 60, fragment_id=2),
        fragment(
            "/1/1/3/", "Odstavec_Dc", "(2) " + "b" * 58 + "1)", fragment_id=3, footnote_refs=("1",)
        ),
        fragment("/2/", "Virtual_PPC"),
        fragment("/2/1/", "PPC", "1) Poznámka.", path="/dokument/poznamkypodcarou/ppc_1"),
    ]
    return build_chunks(fragments, OZ_2026, act=OZ, source="test", max_chars=LONG_PARAGRAPH_LIMIT)


def test_chunk_within_limit_is_a_single_part(oz_chunks: dict[str, EsbirkaChunk]) -> None:
    chunk = oz_chunks["30"]

    assert "#" not in chunk.id
    assert (chunk.part, chunk.part_count) == (1, 1)


def test_long_paragraph_is_split_into_numbered_parts_by_subsection() -> None:
    parts = long_paragraph_chunks()

    assert [(c.id, c.part, c.part_count) for c in parts] == [
        ("cz/sb/2012/89/2026-01-01/uzel/1/1#1", 1, 2),
        ("cz/sb/2012/89/2026-01-01/uzel/1/1#2", 2, 2),
    ]
    assert [c.text[:3] for c in parts] == ["(1)", "(2)"]


def test_parts_keep_the_identification_of_their_paragraph() -> None:
    first, second = long_paragraph_chunks()

    for attribute in ("number", "heading", "label", "breadcrumb", "citation", "eli"):
        assert getattr(first, attribute) == getattr(second, attribute)
    assert first.content_hash != second.content_hash


def test_part_text_fits_the_limit_together_with_its_headings() -> None:
    for part in long_paragraph_chunks():
        headings_length = part.to_embed_text().index(part.text)
        assert headings_length + len(part.text) <= LONG_PARAGRAPH_LIMIT


def test_part_fragment_ids_and_footnotes_come_from_its_own_content() -> None:
    first, second = long_paragraph_chunks()

    assert (first.fragment_ids, first.footnotes) == ([1, 2], [])
    assert (second.fragment_ids, second.footnotes) == ([1, 3], ["1) Poznámka."])


# ---------------------------------------------------------------------------
# Opravy dat
# ---------------------------------------------------------------------------

CARRIED_HEADING = "Nájem nemovité věci"
FOREIGN_HEADING_CORRECTION = Correction(
    id="dph-57-cizi-nadpis",
    target="§ 57",
    operation=Operation.CLEAR_GROUP_HEADING,
    expect=Expectation(group_heading=CARRIED_HEADING),
    reason="§ 57 nepatří pod nadpis § 56a.",
    found=date(2026, 11, 29),
)


def corrected_chunks(max_chars: int = MAX_CHUNK_CHARS) -> list[EsbirkaChunk]:
    """§ 57 bez nadpisu za § 56a, jehož vlastní nadpis se na něj přenáší."""
    fragments = [
        fragment("/1/", "Paragraf", "§ 56a"),
        fragment("/1/1/", "Nadpis_pod", CARRIED_HEADING),
        fragment("/1/2/", "Odstavec_Dc", "(1) Nájem."),
        fragment("/2/", "Paragraf", "§ 57"),
        fragment("/2/1/", "Odstavec_Dc", "(1) " + "a" * 60),
        fragment("/2/2/", "Odstavec_Dc", "(2) " + "b" * 60),
    ]
    return build_chunks(
        fragments,
        OZ_2026,
        act=OZ,
        source="test",
        max_chars=max_chars,
        corrections=[FOREIGN_HEADING_CORRECTION],
    )


def test_correction_removes_the_group_heading_from_chunk_and_embed_text() -> None:
    _, corrected = corrected_chunks()

    assert corrected.group_heading == ""
    assert CARRIED_HEADING not in corrected.to_embed_text()


def test_chunk_lists_the_corrections_applied_to_it() -> None:
    untouched, corrected = corrected_chunks()

    assert untouched.corrections == []
    assert corrected.corrections == ["dph-57-cizi-nadpis"]


def test_content_hash_covers_the_corrected_embed_text() -> None:
    _, corrected = corrected_chunks()

    expected = hashlib.sha256(corrected.to_embed_text().encode()).hexdigest()
    assert corrected.content_hash == expected


def test_correction_holds_for_every_part_of_a_split_unit() -> None:
    _, first, second = corrected_chunks(max_chars=LONG_PARAGRAPH_LIMIT)

    assert (first.id, second.id) == (
        "cz/sb/2012/89/2026-01-01/uzel/2#1",
        "cz/sb/2012/89/2026-01-01/uzel/2#2",
    )
    for part in (first, second):
        assert (part.group_heading, part.corrections) == ("", ["dph-57-cizi-nadpis"])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def run_cli(client: FakeSparqlClient, *arguments: str, today: date = TODAY) -> None:
    chunker_esbirka.main(list(arguments), catalog=EsbirkaCatalog(client), today=today)


def written_chunks(output: Path) -> list[dict[str, Any]]:
    return read_chunk_file(output).chunks


def test_cli_writes_chunks_with_embed_text(oz_client: FakeSparqlClient, tmp_path: Path) -> None:
    output = tmp_path / "oz.json"

    run_cli(oz_client, OZ, "--date", "2026-11-27", "--output", str(output))

    written = written_chunks(output)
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
        "divisions",
        "valid_from",
        "valid_to",
        "fragment_ids",
        "content_hash",
        "footnotes",
        "unit",
        "label",
        "part",
        "part_count",
        "corrections",
        "embed_text",
    }


def test_cli_writes_the_act_the_version_and_the_day_of_retrieval(
    oz_client: FakeSparqlClient, tmp_path: Path
) -> None:
    output = tmp_path / "oz.json"

    run_cli(oz_client, OZ, "--date", "2026-11-27", "--output", str(output), today=TODAY)

    chunk_file = read_chunk_file(output)
    # SPARQL endpoint název aktu nevede.
    assert chunk_file.act == replace(OZ_ACT, title="")
    assert chunk_file.version == OZ_ACT_VERSION
    assert chunk_file.version.retrieved_on == TODAY.isoformat()


def test_cli_reports_act_version_and_counts(
    oz_client: FakeSparqlClient,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_cli(oz_client, OZ, "--date", "2026-11-27", "-o", str(tmp_path / "o.json"))

    printed = capsys.readouterr().out
    assert "Akt: 89/2012 Sb. (21 znění)" in printed
    assert "Znění: 2026-01-01 – 2026-12-31" in printed
    assert "Fragmentů: 53" in printed
    assert "Nalezeno §: 6" in printed
    assert "S nadpisem: 1 (16 %)" in printed
    assert "Se skupinovým nadpisem: 2" in printed


def test_cli_fetches_version_effective_on_given_date(
    oz_client: FakeSparqlClient, tmp_path: Path
) -> None:
    run_cli(oz_client, OZ, "--date", "2027-06-01", "-o", str(tmp_path / "o.json"))

    fragments_query = next(q for q in oz_client.queries if FRAGMENTS_QUERY in q)
    assert f"<{OZ_IRI}/2027-01-01>" in fragments_query


def test_cli_fetches_version_effective_today_by_default(
    oz_client: FakeSparqlClient, tmp_path: Path
) -> None:
    run_cli(oz_client, OZ, "-o", str(tmp_path / "o.json"), today=date(2027, 6, 1))

    fragments_query = next(q for q in oz_client.queries if FRAGMENTS_QUERY in q)
    assert f"<{OZ_IRI}/2027-01-01>" in fragments_query


def test_cli_names_default_output_after_the_act(
    oz_client: FakeSparqlClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    run_cli(oz_client, "/sb/2012/89/", "--date", "2026-11-27")

    assert (tmp_path / "esbirka_sb_2012_89_chunks.json").exists()


def test_cli_exits_with_error_for_unknown_act(
    sparql_client: FakeSparqlClient, capsys: pytest.CaptureFixture[str]
) -> None:
    sparql_client.respond_with_rows(CITATION_QUERY, [])

    with pytest.raises(SystemExit) as exit_info:
        run_cli(sparql_client, "sb/1900/1")

    assert exit_info.value.code == 1
    assert "Chyba: Akt 'sb/1900/1' v e-Sbírce nenalezen." in capsys.readouterr().err


def test_cli_keeps_the_existing_output_when_the_version_has_no_fragments(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "oz.json"
    output.write_text("dosavadní výstup", encoding="utf-8")
    oz_client.respond_with_rows(FRAGMENTS_QUERY, [])

    with pytest.raises(SystemExit) as exit_info:
        run_cli(oz_client, OZ, "--date", "2026-11-27", "--output", str(output))

    assert exit_info.value.code == 1
    assert f"Chyba: Znění {OZ_2026.iri} nemá v e-Sbírce žádný fragment." in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "dosavadní výstup"


def test_cli_keeps_the_existing_output_when_no_chunk_can_be_built(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "oz.json"
    output.write_text("dosavadní výstup", encoding="utf-8")
    part_without_units = {
        "node": f"{OZ_2026.iri}/dokument/norma/cast_1",
        "hierarchy": "/1/",
        "fragment": "https://e/fragment/1",
        "kind": "https://e/typ-fragmentu/Cast",
        "text": "ČÁST PRVNÍ",
    }
    oz_client.respond_with_rows(FRAGMENTS_QUERY, [part_without_units])

    with pytest.raises(SystemExit) as exit_info:
        run_cli(oz_client, OZ, "--date", "2026-11-27", "--output", str(output))

    assert exit_info.value.code == 1
    assert "Chyba: Z 1 fragmentů znění nevznikl žádný chunk" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "dosavadní výstup"


def test_cli_does_not_report_a_malformed_fragment_row_as_a_user_error(
    oz_client: FakeSparqlClient, tmp_path: Path
) -> None:
    row_without_hierarchy = {"node": f"{OZ_2026.iri}/dokument/norma/par_1", "text": "§ 1"}
    oz_client.respond_with_rows(FRAGMENTS_QUERY, [row_without_hierarchy])

    with pytest.raises(KeyError, match="hierarchy"):
        run_cli(oz_client, OZ, "--date", "2026-11-27", "--output", str(tmp_path / "o.json"))


def test_cli_exits_with_error_when_no_version_is_effective(
    oz_client: FakeSparqlClient, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(oz_client, OZ, "--date", "2012-01-01")

    assert exit_info.value.code == 1
    assert "K datu 2012-01-01 není účinné žádné znění." in capsys.readouterr().err


def test_cli_chunks_treaty_from_its_promulgated_text(
    sparql_client: FakeSparqlClient, tmp_path: Path
) -> None:
    sparql_client.respond_with_rows(CITATION_QUERY, [{"citation": "1/2000 Sb. m. s."}])
    sparql_client.respond_with_recording(VERSIONS_QUERY, "sm_2000_1_versions.json")
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "sm_2000_1_fragments.json")
    output = tmp_path / "sm.json"

    run_cli(sparql_client, "sm/2000/1", "--date", "2026-11-27", "-o", str(output))

    written = written_chunks(output)
    assert [chunk["id"] for chunk in written[:2]] == [
        "cz/sm/2000/1/0000-00-00/dokument/prilohy/frag_11068309",
        "cz/sm/2000/1/0000-00-00/dokument/prilohy/cl_1",
    ]
    assert written[1]["source"] == "e-Sbírka sm/2000/1/2000-01-05"


def test_cli_splits_units_longer_than_max_chars(
    oz_client: FakeSparqlClient, tmp_path: Path
) -> None:
    output = tmp_path / "oz.json"

    run_cli(oz_client, OZ, "--date", "2026-11-27", "--max-chars", "300", "-o", str(output))

    ids = [chunk["id"] for chunk in written_chunks(output)]
    assert "cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_1/dil_1/par_3#1" in ids


def test_cli_exits_with_error_when_two_units_share_a_node_path(
    oz_client: FakeSparqlClient, capsys: pytest.CaptureFixture[str]
) -> None:
    paragraph = {
        "node": f"{OZ_2026.iri}/dokument/norma/par_1",
        "kind": "https://opendata.eselpoint.gov.cz/esel-esb/cis-esb-typ-fragmentu/položka/Paragraf",
        "text": "§ 1",
    }
    oz_client.respond_with_rows(
        FRAGMENTS_QUERY,
        [
            paragraph | {"hierarchy": "/1/", "fragment": "https://e/fragment/1"},
            paragraph | {"hierarchy": "/2/", "fragment": "https://e/fragment/2"},
        ],
    )

    with pytest.raises(SystemExit) as exit_info:
        run_cli(oz_client, OZ, "--date", "2026-11-27")

    assert exit_info.value.code == 1
    assert "Chyba: Dvě jednotky znění mají stejné ID chunku" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# CLI — opravy dat
# ---------------------------------------------------------------------------

# Zachyceno při importu, než fixture `default_corrections_dir` výchozí adresář nahradí.
REPOSITORY_CORRECTIONS_DIR = chunker_esbirka.DEFAULT_CORRECTIONS_DIR

OZ_CORRECTION_TOML = """
[[correction]]
id        = "oz-31-nadpis"
target    = "§ 31"
operation = "clear_group_heading"
expect    = { group_heading = "Nezletilí" }
reason    = "Zkušební oprava nad výřezem občanského zákoníku."
found     = 2026-11-29
"""


@pytest.fixture(autouse=True)
def default_corrections_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Výchozí adresář oprav mimo repozitář, aby testy CLI nezávisely na jeho datech."""
    directory = tmp_path / "default-corrections"
    monkeypatch.setattr(chunker_esbirka, "DEFAULT_CORRECTIONS_DIR", directory)
    return directory


def write_oz_corrections(directory: Path, content: str = OZ_CORRECTION_TOML) -> Path:
    path = directory / f"{OZ}.toml"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    return directory


def run_oz_cli(
    client: FakeSparqlClient, output: Path, *arguments: str
) -> dict[str, dict[str, object]]:
    """Spustí CLI nad občanským zákoníkem a vrátí zapsané chunky podle čísla."""
    run_cli(client, OZ, "--date", "2026-11-27", "-o", str(output), *arguments)
    return {chunk["number"]: chunk for chunk in written_chunks(output)}


def test_cli_applies_corrections_from_the_given_directory(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_oz_corrections(tmp_path / "corrections")

    chunks = run_oz_cli(oz_client, tmp_path / "oz.json", "--corrections", str(directory))

    assert (chunks["31"]["group_heading"], chunks["31"]["corrections"]) == ("", ["oz-31-nadpis"])
    assert (chunks["32"]["group_heading"], chunks["32"]["corrections"]) == ("Nezletilí", [])
    assert "Uplatněné opravy: 1 z 1" in capsys.readouterr().out


def test_cli_reads_corrections_from_the_default_directory(
    oz_client: FakeSparqlClient, tmp_path: Path, default_corrections_dir: Path
) -> None:
    write_oz_corrections(default_corrections_dir)

    chunks = run_oz_cli(oz_client, tmp_path / "oz.json")

    assert chunks["31"]["corrections"] == ["oz-31-nadpis"]


def test_default_corrections_directory_is_in_the_repository() -> None:
    repository = Path(chunker_esbirka.__file__).resolve().parent.parent

    assert repository / "corrections" == REPOSITORY_CORRECTIONS_DIR


def test_cli_reports_no_corrections_for_an_act_without_any(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_oz_cli(oz_client, tmp_path / "oz.json")

    assert "opravy" not in capsys.readouterr().out.lower()


@pytest.mark.parametrize(
    ("valid", "changed", "warning"),
    [
        (
            'group_heading = "Nezletilí"',
            'group_heading = "Zletilí"',
            "Varování: oprava oz-31-nadpis (§ 31) se neuplatnila: "
            "cíl má skupinový nadpis „Nezletilí“, oprava očekává „Zletilí“.",
        ),
        (
            'target    = "§ 31"',
            'target    = "§ 999"',
            "Varování: oprava oz-31-nadpis (§ 999) se neuplatnila: cíl ve znění není.",
        ),
    ],
    ids=["stale", "missing"],
)
def test_cli_warns_about_a_correction_that_was_not_applied(
    oz_client: FakeSparqlClient,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    valid: str,
    changed: str,
    warning: str,
) -> None:
    directory = write_oz_corrections(
        tmp_path / "corrections", OZ_CORRECTION_TOML.replace(valid, changed)
    )

    chunks = run_oz_cli(oz_client, tmp_path / "oz.json", "--corrections", str(directory))

    captured = capsys.readouterr()
    assert warning in captured.err
    assert "Uplatněné opravy: 0 z 1" in captured.out
    assert chunks["31"]["group_heading"] == "Nezletilí"


def test_cli_warns_about_a_correction_with_an_ambiguous_target(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    oz_client.respond_with_rows(
        FRAGMENTS_QUERY,
        [
            {
                "node": f"{OZ_IRI}/2026-01-01/dokument/{container}/par_31",
                "hierarchy": hierarchy,
                "fragment": f"https://example.test/fragment/{number}",
                "kind": "https://example.test/typ/Paragraf",
                "text": "§ 31",
            }
            for number, (container, hierarchy) in enumerate(
                [("norma", "/1/"), ("priloha", "/2/")], start=1
            )
        ],
    )
    directory = write_oz_corrections(tmp_path / "corrections")

    run_oz_cli(oz_client, tmp_path / "oz.json", "--corrections", str(directory))

    assert "(§ 31) se neuplatnila: označení cíle má víc jednotek." in capsys.readouterr().err


def test_cli_exits_with_error_for_an_invalid_corrections_file(
    oz_client: FakeSparqlClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_oz_corrections(
        tmp_path / "corrections", OZ_CORRECTION_TOML.replace("clear_group_heading", "smazat")
    )

    with pytest.raises(SystemExit) as exit_info:
        run_oz_cli(oz_client, tmp_path / "oz.json", "--corrections", str(directory))

    assert exit_info.value.code == 1
    assert "Chyba:" in capsys.readouterr().err
    assert oz_client.queries == []
