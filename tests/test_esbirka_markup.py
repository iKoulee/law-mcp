"""Testy převodu inline značek e-Sbírky na čistý text."""

from __future__ import annotations

from esbirka_markup import clean_text, footnote_references, header_line_count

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


def test_clean_text_flattens_table_rows_into_lines_of_cells() -> None:
    markup = (
        '<table class="TABLE0"><tbody><tr><th style="x">CZ-CPA</th><th>Popis</th></tr>'
        "<tr><td>36.00.2</td><td>Úprava vody.</td></tr></tbody></table>"
    )

    assert clean_text(markup) == "CZ-CPA | Popis\n36.00.2 | Úprava vody."


def test_clean_text_keeps_table_row_on_one_line_despite_line_breaks_in_cells() -> None:
    markup = (
        "<table><tr><th>Proudění <br/> vzduchu<br/>m.s<sup>-1</sup></th><th>Popis</th></tr>"
        "<tr><td>Potraviny.<br/> Mimo nápojů.</td><td>A</td></tr></table>"
    )

    assert clean_text(markup) == "Proudění vzduchu m.s-1 | Popis\nPotraviny. Mimo nápojů. | A"


# ---------------------------------------------------------------------------
# header_line_count
# ---------------------------------------------------------------------------


def test_header_line_count_counts_leading_rows_of_header_cells() -> None:
    markup = (
        "<table><tr><th>Teplota</th><th>Doba</th></tr><tr><th>(°C)</th><th>(min)</th></tr>"
        "<tr><td>20</td><td>480</td></tr><tr><th>Mezisoučet</th><th>1</th></tr></table>"
    )

    assert header_line_count(markup) == 2


# ---------------------------------------------------------------------------
# footnote_references
# ---------------------------------------------------------------------------


def test_footnote_references_lists_linked_footnote_numbers_in_order() -> None:
    markup = (
        'předpisy unie<a data-odkaz-id="1" href="#" class="int_odkaz"><sup>2</sup>)</a>'
        ' a směrnice<a href="#" class="int_odkaz"><sup>1a</sup>)</a>.'
    )

    assert footnote_references(markup) == ("2", "1a")


def test_footnote_references_ignore_the_label_of_the_footnote_itself() -> None:
    assert footnote_references("<var><sup>2</sup>)</var> Nařízení") == ()


def test_footnote_references_ignore_superscript_without_parenthesis() -> None:
    assert footnote_references('<a href="#" class="int_odkaz">m<sup>2</sup></a>') == ()
