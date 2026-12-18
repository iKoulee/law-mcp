"""Testy rozboru označení jednotky, jak ho píše člověk."""

from __future__ import annotations

import pytest

from law_model import UnitKind
from unit_label import UnitLabelError, UnitSelector, parse_unit_label, unit_label


@pytest.mark.parametrize("text", ["§ 2079", "§2079", "2079", "par. 2079", "paragraf 2079"])
def test_paragraph_is_named_by_its_number_with_or_without_the_section_sign(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.PARAGRAPH, "2079")


def test_paragraph_number_keeps_its_letter() -> None:
    assert parse_unit_label("§ 10A") == UnitSelector(UnitKind.PARAGRAPH, "10a")


@pytest.mark.parametrize("text", ["Čl. 5", "čl 5", "článek 5", "Clanek 5"])
def test_article_is_named_by_its_abbreviation_or_full_word(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.ARTICLE, "5")


def test_roman_article_number_stays_upper_case() -> None:
    assert parse_unit_label("čl. iv") == UnitSelector(UnitKind.ARTICLE, "IV")


@pytest.mark.parametrize("text", ["Příloha č. 2", "příloha 2", "priloha c. 2"])
def test_attachment_is_named_by_its_number(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.ATTACHMENT, "2")


@pytest.mark.parametrize(
    ("text", "number"), [("Příloha I", "I"), ("příloha iv", "IV"), ("příloha č. XL", "XL")]
)
def test_roman_annex_number_is_stored_upper_case(text: str, number: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.ATTACHMENT, number)


@pytest.mark.parametrize("text", ["Příloha", "priloha"])
def test_attachment_without_number_is_the_first_one(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.ATTACHMENT, "1")


def test_abbreviation_of_number_is_not_a_roman_annex_number() -> None:
    with pytest.raises(UnitLabelError):
        parse_unit_label("příloha c.")


@pytest.mark.parametrize(
    "text",
    [
        "bod 12 odůvodnění",
        "12. bod odůvodnění",
        "bod odůvodnění 12",
        "odůvodnění 12",
        "oduvodneni 12",
    ],
)
def test_recital_label_names_the_recital(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.RECITAL, "12")


@pytest.mark.parametrize("text", ["bod 1.1.3", "Bod 1.1.3", "1.1.3"])
def test_numbered_point_is_named_by_its_dotted_number(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.POINT, "1.1.3")


def test_preamble_has_no_number() -> None:
    assert parse_unit_label("Preambule") == UnitSelector(UnitKind.PREAMBLE, "preambule")


@pytest.mark.parametrize("text", ["celý text", "Celý text", "cely text"])
def test_whole_text_has_no_number(text: str) -> None:
    assert parse_unit_label(text) == UnitSelector(UnitKind.WHOLE_TEXT, "cely_text")


def test_label_of_an_unknown_kind_is_refused() -> None:
    with pytest.raises(UnitLabelError, match=r"„odst\. 2“"):
        parse_unit_label("odst. 2")


@pytest.mark.parametrize(
    ("unit", "number", "label"),
    [
        (UnitKind.PARAGRAPH, "2079a", "§ 2079a"),
        (UnitKind.ARTICLE, "IV", "čl. IV"),
        (UnitKind.ATTACHMENT, "2", "příloha č. 2"),
        (UnitKind.ATTACHMENT, "II", "příloha II"),
        (UnitKind.RECITAL, "12", "bod 12 odůvodnění"),
        (UnitKind.PREAMBLE, "preambule", "preambule"),
        (UnitKind.WHOLE_TEXT, "cely_text", "celý text"),
        (UnitKind.POINT, "1.1.3", "bod 1.1.3"),
    ],
)
def test_unit_label_names_the_unit_as_parse_reads_it(
    unit: UnitKind, number: str, label: str
) -> None:
    selector = UnitSelector(unit, number)

    assert (unit_label(selector), parse_unit_label(label)) == (label, selector)
