"""Text Formexu 4: řádky jednotky s hloubkou, poznámky pod čarou a tabulky."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from formex_markup import Footnote, FootnoteIndex, FormexError, FormexNode, unit_nodes
from unit_splitting import split_into_parts


def nodes(markup: str) -> list[FormexNode]:
    element = ET.fromstring(markup)
    return unit_nodes([element], FootnoteIndex(element))


def texts(markup: str) -> list[str]:
    return [node.text for node in nodes(markup)]


def test_alinea_is_one_line_with_spaces_collapsed() -> None:
    assert texts("<ALINEA>Toto nařízení\n  se vztahuje\xa0na systémy.</ALINEA>") == [
        "Toto nařízení se vztahuje na systémy."
    ]


def test_quotation_marks_come_from_their_code() -> None:
    markup = (
        '<ALINEA><QUOT.START CODE="201E" ID="QS1" REF.END="QE1"/>autentizací'
        '<QUOT.END CODE="201C" ID="QE1" REF.START="QS1"/> postup</ALINEA>'
    )

    assert texts(markup) == ["„autentizací“ postup"]


def test_paragraph_number_starts_its_first_line() -> None:
    markup = (
        "<ARTICLE><PARAG><NO.PARAG>1.</NO.PARAG><ALINEA>Úvod.</ALINEA>"
        "<ALINEA>Druhý pododstavec.</ALINEA></PARAG>"
        "<PARAG><NO.PARAG>2.</NO.PARAG><ALINEA>Další.</ALINEA></PARAG></ARTICLE>"
    )

    assert texts(markup) == ["1. Úvod.", "Druhý pododstavec.", "2. Další."]


def depths(markup: str) -> list[tuple[int, str]]:
    element = ET.fromstring(markup)
    return [(node.depth, node.text) for node in unit_nodes([element], FootnoteIndex(element))]


def test_list_items_are_deeper_than_their_introduction() -> None:
    markup = (
        '<PARAG><NO.PARAG>2.</NO.PARAG><ALINEA><P>Toto nařízení:</P><LIST TYPE="alpha">'
        "<ITEM><NP><NO.P>a)</NO.P><TXT>stanoví podmínky,</TXT>"
        '<P><LIST TYPE="roman"><ITEM><NP><NO.P>i)</NO.P><TXT>první</TXT></NP></ITEM></LIST></P>'
        "</NP></ITEM></LIST></ALINEA></PARAG>"
    )

    assert depths(markup) == [
        (1, "2. Toto nařízení:"),
        (2, "a) stanoví podmínky,"),
        (3, "i) první"),
    ]


def test_dash_list_item_starts_with_a_dash() -> None:
    markup = (
        '<LIST TYPE="DASH"><ITEM><P>v případě právnické osoby: název,</P></ITEM>'
        "<ITEM><P>v případě fyzické osoby: jméno osoby;</P></ITEM></LIST>"
    )

    assert texts(markup) == [
        "— v případě právnické osoby: název,",
        "— v případě fyzické osoby: jméno osoby;",
    ]


def test_footnote_is_marked_in_the_text_and_kept_with_the_line() -> None:
    markup = (
        "<ALINEA>Není dotčeno nařízení (EU) 2016/679"
        '<NOTE NOTE.ID="E0001" NUMBERING="ARAB" TYPE="FOOTNOTE"><P>Nařízení ze dne '
        '<DATE ISO="20160427">27. dubna 2016</DATE> (<REF.DOC.OJ COLL="L">Úř. věst. L 119</REF.DOC.OJ>).'
        "</P></NOTE>.</ALINEA>"
    )

    [node] = nodes(markup)

    assert node.text == "Není dotčeno nařízení (EU) 2016/679 1)."
    assert node.footnotes == (Footnote("1", "Nařízení ze dne 27. dubna 2016 (Úř. věst. L 119)."),)


def test_quotation_note_keeps_its_own_mark() -> None:
    markup = (
        '<ALINEA>nařízení (EU) 2024/1689<NOTE NOTE.ID="E0061" NUMBER.ORG="*" NUMBERING="STAR" '
        'TYPE="QUOTATION"><P>Nařízení (EU) 2024/1689 ze dne 13. června 2024.</P></NOTE></ALINEA>'
    )

    [node] = nodes(markup)

    assert node.text == "nařízení (EU) 2024/1689 *)"
    assert [footnote.mark for footnote in node.footnotes] == ["*"]


def test_reference_to_a_note_given_elsewhere_carries_that_note() -> None:
    markup = (
        '<TBL><GR.NOTES><NOTE NOTE.ID="E0005" NUMBERING="ARAB" TYPE="TABLE">'
        "<P>Nařízení (EU) 2017/746.</P></NOTE></GR.NOTES><CORPUS><ROW>"
        '<CELL COL="1">Výrobci prostředků<NOTE NOTE.REF="E0005" NUMBERING="ARAB" TYPE="TABLE"/></CELL>'
        "</ROW></CORPUS></TBL>"
    )

    [node] = nodes(markup)

    assert node.text == "Výrobci prostředků 5)"
    assert node.footnotes == (Footnote("5", "Nařízení (EU) 2017/746."),)


def test_reference_to_a_missing_note_is_refused() -> None:
    markup = '<ALINEA>text<NOTE NOTE.REF="E0009"/></ALINEA>'

    with pytest.raises(FormexError, match="E0009"):
        nodes(markup)


TABLE = (
    "<GR.SEQ><TITLE><TI><P>Odvětví s vysokou kritičností</P></TI></TITLE>"
    '<TBL COLS="2"><CORPUS>'
    '<ROW TYPE="HEADER"><CELL COL="1" TYPE="HEADER">Odvětví</CELL>'
    '<CELL COL="2" TYPE="HEADER">Druh subjektu</CELL></ROW>'
    '<ROW><CELL COL="1"><NP><NO.P>1.</NO.P><TXT>Energetika</TXT></NP></CELL>'
    '<CELL COL="2"><P>Dodavatelé</P><P>elektřiny</P></CELL></ROW>'
    '<ROW><CELL COL="1"><NP><NO.P>2.</NO.P><TXT>Doprava</TXT></NP></CELL>'
    '<CELL COL="2">Letecké společnosti</CELL></ROW>'
    "</CORPUS></TBL></GR.SEQ>"
)


def test_table_is_one_node_with_a_line_per_row_and_cells_separated() -> None:
    title, table = nodes(TABLE)

    assert table.text == (
        "Odvětví | Druh subjektu\n"
        "1. Energetika | Dodavatelé elektřiny\n"
        "2. Doprava | Letecké společnosti"
    )
    assert table.depth == title.depth


def test_header_rows_of_a_table_are_its_header_lines() -> None:
    _, table = nodes(TABLE)

    assert table.header_lines == 1


def test_long_table_splits_by_rows_repeating_its_header() -> None:
    _, table = nodes(TABLE)

    pieces = split_into_parts([table], limit=60)

    assert [piece.text for [piece] in pieces] == [
        "Odvětví | Druh subjektu\n1. Energetika | Dodavatelé elektřiny",
        "Odvětví | Druh subjektu\n2. Doprava | Letecké společnosti",
    ]


def test_quoted_provision_of_an_amendment_is_deeper_than_its_introduction() -> None:
    markup = (
        "<ALINEA><P>Doplňuje se nový pododstavec, který zní:</P>"
        '<QUOT.S LEVEL="1"><ALINEA>Při přijímání aktů…</ALINEA></QUOT.S></ALINEA>'
    )

    assert depths(markup) == [
        (0, "Doplňuje se nový pododstavec, který zní:"),
        (1, "Při přijímání aktů…"),
    ]


def test_lines_with_the_same_text_are_distinct_nodes() -> None:
    first, second = nodes("<NP><P>a</P><P>a</P></NP>")

    assert first != second
