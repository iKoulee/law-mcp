"""Chunky aktu EU z jednotek textu Formexu."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from chunk import DuplicateChunkIdError
from chunker_eurlex import build_chunks, chunk_file_name
from conftest import formex_fixture, formex_zip
from eurlex_formex import FormexText, FormexUnit, parse_text, read_package
from formex_markup import Footnote, FormexNode
from law_model import ActVersion, Division, UnitKind

EIDAS = "eu/reg/2014/910"
CONSOLIDATED = ActVersion(
    version_id="eu/reg/2014/910/2024-10-18",
    act_id=EIDAS,
    valid_from="2024-10-18",
    valid_to=None,
    is_promulgated=False,
    source_iri="http://publications.europa.eu/resource/celex/02014R0910-20241018",
    retrieved_on="2026-12-12",
)


def lines(*texts: str) -> list[FormexNode]:
    return [FormexNode(position, depth=0, text=text) for position, text in enumerate(texts)]


def unit(
    kind: UnitKind,
    number: str,
    content: Sequence[FormexNode] = (),
    heading: str = "",
    divisions: tuple[Division, ...] = (),
) -> FormexUnit:
    return FormexUnit(kind, number, heading, list(content), divisions)


def test_article_chunk_is_identified_by_the_version_and_the_article() -> None:
    [chunk] = build_chunks(CONSOLIDATED, [unit(UnitKind.ARTICLE, "5a", lines("Text."))])

    assert (chunk.id, chunk.unit, chunk.number, chunk.label) == (
        "eu/reg/2014/910/2024-10-18/art_5a",
        "clanek",
        "5a",
        "Čl. 5a",
    )


@pytest.mark.parametrize(
    ("kind", "number", "chunk_id", "label"),
    [
        (UnitKind.ATTACHMENT, "II", "eu/reg/2014/910/2024-10-18/anx_II", "Příloha II"),
        (UnitKind.RECITAL, "12", "eu/reg/2014/910/2024-10-18/rct_12", "bod 12 odůvodnění"),
    ],
)
def test_annex_and_recital_are_named_as_eur_lex_names_them(
    kind: UnitKind, number: str, chunk_id: str, label: str
) -> None:
    [chunk] = build_chunks(CONSOLIDATED, [unit(kind, number, lines("Text."))])

    assert (chunk.id, chunk.unit, chunk.label) == (chunk_id, kind.value, label)


def test_chunk_text_is_the_lines_of_the_unit() -> None:
    article = unit(UnitKind.ARTICLE, "1", lines("1. První odstavec.", "a) písmeno;"))

    [chunk] = build_chunks(CONSOLIDATED, [article])

    assert (chunk.text, chunk.char_count) == ("1. První odstavec.\na) písmeno;", 30)


def test_divisions_of_the_article_make_its_breadcrumb() -> None:
    divisions = (
        Division("/div_2", "KAPITOLA II", "ELEKTRONICKÁ IDENTIFIKACE"),
        Division("/div_2/div_1", "ODDÍL 1", "Evropská peněženka digitální identity"),
    )

    [chunk] = build_chunks(CONSOLIDATED, [unit(UnitKind.ARTICLE, "5a", divisions=divisions)])

    assert (chunk.breadcrumb, chunk.divisions) == (
        "KAPITOLA II ELEKTRONICKÁ IDENTIFIKACE > ODDÍL 1 Evropská peněženka digitální identity",
        list(divisions),
    )


def test_footnotes_of_the_unit_are_listed_once_with_their_marks() -> None:
    directive = Footnote("1", "Směrnice 1999/93/ES.")
    quoted = Footnote("*", "Úř. věst. L 257.")
    content = [
        FormexNode(0, depth=0, text="Podle směrnice 1)", footnotes=(directive,)),
        FormexNode(1, depth=0, text="a nařízení *) a směrnice 1)", footnotes=(quoted, directive)),
    ]

    [chunk] = build_chunks(CONSOLIDATED, [unit(UnitKind.ARTICLE, "1", content)])

    assert chunk.footnotes == ["1) Směrnice 1999/93/ES.", "*) Úř. věst. L 257."]


def test_chunk_carries_validity_and_source_of_its_version() -> None:
    ended = replace(CONSOLIDATED, valid_to="2026-05-31")

    [chunk] = build_chunks(ended, [unit(UnitKind.ARTICLE, "1")])

    assert (chunk.valid_from, chunk.valid_to, chunk.source) == (
        "2024-10-18",
        "2026-05-31",
        "EUR-Lex eu/reg/2014/910/2024-10-18",
    )


def test_article_carries_the_eli_of_its_version() -> None:
    [chunk] = build_chunks(CONSOLIDATED, [unit(UnitKind.ARTICLE, "1")])

    assert chunk.eli == "http://data.europa.eu/eli/reg/2014/910/2024-10-18"


def test_recital_carries_the_eli_of_the_official_journal_text_it_comes_from() -> None:
    [chunk] = build_chunks(CONSOLIDATED, [unit(UnitKind.RECITAL, "12")])

    assert chunk.eli == "http://data.europa.eu/eli/reg/2014/910/oj"


def test_content_hash_is_the_sha256_of_the_embed_text() -> None:
    article = unit(UnitKind.ARTICLE, "1", lines("Text."), heading="Předmět")

    [chunk] = build_chunks(CONSOLIDATED, [article])

    embed_text = "Čl. 1 – Předmět\nText."
    assert chunk.to_embed_text() == embed_text
    assert chunk.content_hash == hashlib.sha256(embed_text.encode()).hexdigest()


def test_same_recital_has_the_same_content_hash_in_two_versions() -> None:
    recital = unit(UnitKind.RECITAL, "12", lines("(12) Text bodu odůvodnění."))
    later = replace(CONSOLIDATED, version_id=f"{EIDAS}/2026-06-01", valid_from="2026-06-01")

    [first] = build_chunks(CONSOLIDATED, [recital])
    [second] = build_chunks(later, [recital])

    assert first.id != second.id
    assert first.content_hash == second.content_hash


def test_long_unit_is_split_into_parts_with_their_own_footnotes() -> None:
    note = Footnote("1", "Poznámka.")
    content = [
        FormexNode(0, depth=0, text="1. " + "a" * 37),
        FormexNode(1, depth=0, text="2. " + "b" * 37),
        FormexNode(2, depth=0, text="3. " + "c" * 34 + " 1)", footnotes=(note,)),
    ]

    chunks = build_chunks(CONSOLIDATED, [unit(UnitKind.ARTICLE, "1", content)], max_chars=90)

    assert [(chunk.id, chunk.part, chunk.part_count) for chunk in chunks] == [
        ("eu/reg/2014/910/2024-10-18/art_1#1", 1, 2),
        ("eu/reg/2014/910/2024-10-18/art_1#2", 2, 2),
    ]
    assert [chunk.text.count("\n") + 1 for chunk in chunks] == [2, 1]
    assert [chunk.footnotes for chunk in chunks] == [[], ["1) Poznámka."]]


def test_two_units_with_the_same_id_are_refused() -> None:
    twice = [unit(UnitKind.ARTICLE, "3"), unit(UnitKind.ARTICLE, "3")]

    with pytest.raises(DuplicateChunkIdError, match=re.escape(f"{CONSOLIDATED.version_id}/art_3")):
        build_chunks(CONSOLIDATED, twice)


@pytest.mark.parametrize(
    ("version_id", "name"),
    [
        ("eu/reg/2014/910/2024-10-18", "reg_2014_910_2024-10-18.json"),
        ("eu/reg_impl/2015/1502/oj", "reg_impl_2015_1502_oj.json"),
    ],
)
def test_chunk_file_is_named_after_the_version(version_id: str, name: str) -> None:
    assert chunk_file_name(replace(CONSOLIDATED, version_id=version_id)) == name


def test_consolidated_eidas_gets_the_recitals_of_the_official_journal_text(
    tmp_path: Path,
) -> None:
    official_journal = parsed_package("eidas_oj", tmp_path)
    consolidated = parsed_package("eidas_consolidated", tmp_path)

    chunks = build_chunks(CONSOLIDATED, [*official_journal.recitals, *consolidated.units])

    assert [chunk.id.removeprefix(f"{CONSOLIDATED.version_id}/") for chunk in chunks] == [
        "rct_1",
        "rct_2",
        "rct_3",
        "art_1",
        "art_2",
        "art_5a#1",
        "art_5a#2",
        "anx_II",
    ]
    assert all(chunk.text and chunk.content_hash for chunk in chunks)


def parsed_package(name: str, tmp_path: Path) -> FormexText:
    return parse_text(read_package(formex_zip(tmp_path / f"{name}.zip", formex_fixture(name))))
