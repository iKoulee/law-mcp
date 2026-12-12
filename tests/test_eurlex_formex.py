"""Struktura textu aktu EU z balíku Formexu 4: články, členění, přílohy, odůvodnění."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import formex_fixture, formex_zip
from eurlex_formex import FormexText, parse_text, read_package
from formex_markup import FormexError
from law_model import Division, UnitKind

OJ_MAIN = "L_2014257CS.01007301.xml"
OJ_ANNEX_I = "L_2014257CS.01011101.xml"
OJ_ANNEX_II = "L_2014257CS.01011201.xml"


def parsed(name: str, tmp_path: Path) -> FormexText:
    return parse_text(read_package(formex_zip(tmp_path / f"{name}.zip", formex_fixture(name))))


def test_package_documents_follow_the_descriptor_not_the_zip(tmp_path: Path) -> None:
    files = formex_fixture("eidas_oj")
    reordered = {name: files[name] for name in sorted(files, reverse=True)}

    documents = read_package(formex_zip(tmp_path / "eidas.zip", reordered))

    assert [document.tag for document in documents] == ["ACT", "ANNEX", "ANNEX"]
    assert documents[1].findtext("TITLE/TI/P") == "PŘÍLOHA I"


def test_package_without_a_descriptor_is_refused(tmp_path: Path) -> None:
    files = formex_fixture("eidas_oj")
    del files["L_2014257CS.01007301.doc.xml"]

    with pytest.raises(FormexError, match="deskriptor"):
        read_package(formex_zip(tmp_path / "eidas.zip", files))


def test_package_without_a_described_file_is_refused(tmp_path: Path) -> None:
    files = formex_fixture("eidas_oj")
    del files[OJ_ANNEX_II]

    with pytest.raises(FormexError, match=re.escape(OJ_ANNEX_II)):
        read_package(formex_zip(tmp_path / "eidas.zip", files))


def test_damaged_package_is_refused(tmp_path: Path) -> None:
    damaged = tmp_path / "eidas.zip"
    damaged.write_bytes(b"None of the requests returned successfully a redirection.")

    with pytest.raises(FormexError, match=r"eidas\.zip"):
        read_package(damaged)


def test_package_with_malformed_xml_is_refused(tmp_path: Path) -> None:
    files = formex_fixture("eidas_oj")
    files[OJ_ANNEX_I] = b"<ANNEX><TITLE>"

    with pytest.raises(FormexError, match=re.escape(OJ_ANNEX_I)):
        read_package(formex_zip(tmp_path / "eidas.zip", files))


def test_articles_of_a_consolidated_version_with_number_and_heading(tmp_path: Path) -> None:
    text = parsed("eidas_consolidated", tmp_path)

    articles = [unit for unit in text.units if unit.unit is UnitKind.ARTICLE]
    assert [(unit.number, unit.heading) for unit in articles] == [
        ("1", "Předmět"),
        ("2", "Oblast působnosti"),
        ("5a", "Evropské peněženky digitální identity"),
    ]


def test_article_content_is_its_text_without_number_and_heading(tmp_path: Path) -> None:
    article_2 = parsed("eidas_consolidated", tmp_path).units[1]

    assert [(node.depth, node.text[:40]) for node in article_2.content] == [
        (1, "1. Toto nařízení se vztahuje na systémy "),
        (1, "2. Toto nařízení se nevztahuje na poskyt"),
        (1, "3. Tímto nařízením nejsou dotčeny právo "),
        (1, "4. Tímto nařízením není dotčeno nařízení"),
    ]
    assert article_2.content[3].footnotes[0].text.startswith("Nařízení Evropského parlamentu")


def test_article_carries_the_divisions_it_lies_in(tmp_path: Path) -> None:
    article_5a = parsed("eidas_consolidated", tmp_path).units[2]

    assert article_5a.divisions == (
        Division("/div_2", "KAPITOLA II", "ELEKTRONICKÁ IDENTIFIKACE"),
        Division("/div_2/div_1", "ODDÍL 1", "evropská peněženka digitální identity"),
    )


def test_annex_of_a_consolidated_version_follows_the_articles(tmp_path: Path) -> None:
    annex = parsed("eidas_consolidated", tmp_path).units[-1]

    assert (annex.unit, annex.number, annex.heading, annex.divisions) == (
        UnitKind.ATTACHMENT,
        "II",
        "",
        (),
    )
    assert [(node.depth, node.text[:30]) for node in annex.content[:3]] == [
        (1, "POŽADAVKY NA KVALIFIKOVANÉ PRO"),
        (1, "1. Kvalifikované prostředky pr"),
        (2, "a) byla přiměřeně zajištěna dů"),
    ]


def test_oj_annexes_from_separate_files_in_descriptor_order(tmp_path: Path) -> None:
    text = parsed("eidas_oj", tmp_path)

    assert [(unit.unit, unit.number) for unit in text.units] == [
        (UnitKind.ARTICLE, "1"),
        (UnitKind.ARTICLE, "2"),
        (UnitKind.ATTACHMENT, "I"),
        (UnitKind.ATTACHMENT, "II"),
    ]


def annex(title: str) -> ET.Element:
    return ET.fromstring(f"<ANNEX><TITLE>{title}</TITLE><CONTENTS><P>Text.</P></CONTENTS></ANNEX>")


def test_annex_heading_is_its_subtitle() -> None:
    title = "<TI><P>PŘÍLOHA\xa0V</P></TI><STI><P>POŽADAVKY NA POTVRZENÍ ATRIBUTŮ</P></STI>"

    [unit] = parse_text([annex(title)]).units

    assert (unit.number, unit.heading) == ("V", "POŽADAVKY NA POTVRZENÍ ATRIBUTŮ")


def test_annex_heading_may_follow_the_number_in_its_title() -> None:
    title = "<TI><P>PŘÍLOHA\xa0X</P><P>Právní předpisy Unie o rozsáhlých systémech</P></TI>"

    [unit] = parse_text([annex(title)]).units

    assert (unit.number, unit.heading) == ("X", "Právní předpisy Unie o rozsáhlých systémech")


def test_unnumbered_annex_is_numbered_by_its_order() -> None:
    units = parse_text([annex("<TI><P>PŘÍLOHA</P></TI>")]).units

    assert [unit.number for unit in units] == ["1"]


def test_recitals_of_the_oj_preamble(tmp_path: Path) -> None:
    recitals = parsed("eidas_oj", tmp_path).recitals

    assert [(unit.unit, unit.number) for unit in recitals] == [
        (UnitKind.RECITAL, "1"),
        (UnitKind.RECITAL, "2"),
        (UnitKind.RECITAL, "3"),
    ]
    assert recitals[0].content[0].text.startswith("(1) Budování důvěryhodnosti on-line prostředí")
    assert recitals[2].content[0].footnotes != ()


def test_document_of_an_unknown_kind_is_refused() -> None:
    corrigendum = ET.fromstring("<CORR><CONTENTS><P>Oprava.</P></CONTENTS></CORR>")

    with pytest.raises(FormexError, match="CORR"):
        parse_text([corrigendum])


def test_article_without_a_number_is_refused() -> None:
    act = ET.fromstring(
        "<ACT><ENACTING.TERMS><ARTICLE><TI.ART>Článek</TI.ART><ALINEA>Text.</ALINEA></ARTICLE>"
        "</ENACTING.TERMS></ACT>"
    )

    with pytest.raises(FormexError, match="Článek"):
        parse_text([act])


def test_recital_without_a_number_is_refused() -> None:
    act = ET.fromstring(
        "<ACT><PREAMBLE><GR.CONSID><CONSID><NP><NO.P>*</NO.P><TXT>Text.</TXT></NP></CONSID>"
        "</GR.CONSID></PREAMBLE></ACT>"
    )

    with pytest.raises(FormexError, match="odůvodnění"):
        parse_text([act])


def test_consolidated_version_has_no_recitals(tmp_path: Path) -> None:
    assert parsed("eidas_consolidated", tmp_path).recitals == []
