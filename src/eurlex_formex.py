"""Struktura textu aktu EU z balíku Formexu 4: články, členění, přílohy a odůvodnění.

Balík (zip) nese deskriptor `….doc.xml` (u novějších `….doc.fmx.xml`) a soubory
dokumentu: hlavní soubor s aktem a u textu v Úředním věstníku i přílohy, každou
ve vlastním souboru. Pořadí souborů dává deskriptor, ne zip.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.etree.ElementTree import Element

from formex_markup import FootnoteIndex, FormexError, FormexNode, unit_nodes
from law_model import Division, UnitKind

_DESCRIPTOR = re.compile(r"\.doc(\.fmx)?\.xml$")
# Soubory dokumentu v deskriptoru: hlavní (DOC.MAIN.PUB) a připojené (DOC.SUB.PUB).
_DOCUMENT_FILES = "FMX"
_FILE_REFERENCE = "REF.PHYS"
_FILE = "FILE"

# Kořeny souborů, kterým parser rozumí: akt v Úředním věstníku, jeho příloha
# a konsolidované znění.
_DOCUMENT_ROOTS = frozenset({"ACT", "ANNEX", "CONS.ACT"})
_ENACTING_TERMS = "ENACTING.TERMS"
_DIVISION = "DIVISION"
_ARTICLE = "ARTICLE"
_ARTICLE_TITLE = "TI.ART"
_ARTICLE_SUBTITLE = "STI.ART"
_ARTICLE_HEADINGS = frozenset({_ARTICLE_TITLE, _ARTICLE_SUBTITLE})
_TITLE = "TITLE"
_TITLE_LINES = "TI"
_SUBTITLE = "STI"
# Formex prvky členění neidentifikuje, cesta je proto jejich pořadí: "/div_2/div_1".
_DIVISION_PATH_STEP = "/div_"
_ARTICLE_NUMBER = re.compile(r"Článek\s+(\d+[a-z]*)")
# Příloha textu v Úředním věstníku je samostatný soubor, konsolidované znění ji nese v sobě.
_ANNEX_DOCUMENT = "ANNEX"
_CONSOLIDATED_ANNEX = "CONS.ANNEX"
_ANNEX_CONTENTS = "CONTENTS"
_PREAMBLE = "PREAMBLE"
_RECITAL = "CONSID"
_RECITAL_NUMBER = "NP/NO.P"
_RECITAL_NUMBER_PATTERN = re.compile(r"\((\d+)\)")
_ANNEX_NUMBER = re.compile(r"PŘÍLOHA\s+([IVXLCDM]+|\d+[a-z]*)\b")


@dataclass(frozen=True)
class FormexUnit:
    """Jednotka textu aktu EU, ze které vzniká chunk: článek, příloha, bod odůvodnění."""

    unit: UnitKind
    number: str  # "5a", "II", "12"
    heading: str
    content: list[FormexNode]  # řádky textu bez označení a nadpisu jednotky
    divisions: tuple[Division, ...] = ()  # prvky členění od nejvyššího


@dataclass(frozen=True)
class FormexText:
    """Jednotky textu v pořadí dokumentu a body odůvodnění zvlášť."""

    units: list[FormexUnit]
    recitals: list[FormexUnit]  # body odůvodnění; konsolidované znění je nenese


def read_package(path: Path) -> list[Element]:
    """Kořeny souborů dokumentu v balíku v pořadí, které dává deskriptor."""
    try:
        with zipfile.ZipFile(path) as package:
            return [_document(package, name) for name in _document_files(package)]
    except zipfile.BadZipFile as error:
        raise FormexError(f"{path.name}: balík není zip ({error}).") from error


def _document_files(package: zipfile.ZipFile) -> list[str]:
    descriptors = [name for name in package.namelist() if _DESCRIPTOR.search(name)]
    if len(descriptors) != 1:
        raise FormexError(f"{package.filename}: balík nemá právě jeden deskriptor ({descriptors}).")
    files = _document(package, descriptors[0]).find(_DOCUMENT_FILES)
    if files is None:
        raise FormexError(f"{descriptors[0]}: deskriptor nevede soubory dokumentu.")
    return [reference.attrib[_FILE] for reference in files.iter(_FILE_REFERENCE)]


def _document(package: zipfile.ZipFile, name: str) -> Element:
    try:
        return ET.fromstring(package.read(name))
    except KeyError as error:
        raise FormexError(f"{name}: deskriptor soubor vede, balík ho nemá.") from error
    except ET.ParseError as error:
        raise FormexError(f"{name}: soubor není platné XML ({error}).") from error


def parse_text(documents: Sequence[Element]) -> FormexText:
    """Jednotky textu z kořenů souborů balíku (výstup `read_package`): články, pak přílohy."""
    articles: list[FormexUnit] = []
    recitals: list[FormexUnit] = []
    annexes: list[tuple[Element, FootnoteIndex]] = []
    for document in documents:
        if document.tag not in _DOCUMENT_ROOTS:
            raise FormexError(f"Neznámý druh dokumentu Formexu: {document.tag}.")
        notes = FootnoteIndex(document)
        for preamble in document.iter(_PREAMBLE):
            recitals.extend(_recital(recital, notes) for recital in preamble.iter(_RECITAL))
        for terms in document.iter(_ENACTING_TERMS):
            articles.extend(_articles(terms, notes, ()))
        annexes.extend((annex, notes) for annex in _annex_elements(document))
    return FormexText(
        units=[
            *articles,
            *(_annex(annex, notes, ordinal) for ordinal, (annex, notes) in enumerate(annexes, 1)),
        ],
        recitals=recitals,
    )


def _articles(
    container: Element, notes: FootnoteIndex, divisions: tuple[Division, ...]
) -> Iterator[FormexUnit]:
    parent_path = divisions[-1].path if divisions else ""
    division_count = 0
    for child in container:
        if child.tag == _DIVISION:
            division_count += 1
            path = f"{parent_path}{_DIVISION_PATH_STEP}{division_count}"
            yield from _articles(child, notes, (*divisions, _division(child, path, notes)))
        elif child.tag == _ARTICLE:
            yield _article(child, notes, divisions)


def _division(division: Element, path: str, notes: FootnoteIndex) -> Division:
    return Division(
        path,
        label=_line(division.find(f"{_TITLE}/{_TITLE_LINES}"), notes),
        heading=_line(division.find(f"{_TITLE}/{_SUBTITLE}"), notes),
    )


def _article(article: Element, notes: FootnoteIndex, divisions: tuple[Division, ...]) -> FormexUnit:
    title = _line(article.find(_ARTICLE_TITLE), notes)
    match = _ARTICLE_NUMBER.search(title)
    if match is None:
        raise FormexError(f"Článek bez čísla: {title!r}.")
    return FormexUnit(
        UnitKind.ARTICLE,
        number=match.group(1),
        heading=_line(article.find(_ARTICLE_SUBTITLE), notes),
        content=unit_nodes(
            (child for child in article if child.tag not in _ARTICLE_HEADINGS), notes
        ),
        divisions=divisions,
    )


def _recital(recital: Element, notes: FootnoteIndex) -> FormexUnit:
    """Bod odůvodnění „(12) …“; číslo zůstává i v textu, jak ho akt uvádí."""
    marker = (recital.findtext(_RECITAL_NUMBER) or "").strip()
    match = _RECITAL_NUMBER_PATTERN.fullmatch(marker)
    if match is None:
        raise FormexError(f"Bod odůvodnění bez čísla: {marker!r}.")
    return FormexUnit(
        UnitKind.RECITAL, number=match.group(1), heading="", content=unit_nodes([recital], notes)
    )


def _annex_elements(document: Element) -> list[Element]:
    if document.tag == _ANNEX_DOCUMENT:
        return [document]
    return list(document.iter(_CONSOLIDATED_ANNEX))


def _annex(annex: Element, notes: FootnoteIndex, ordinal: int) -> FormexUnit:
    """Příloha bez čísla („PŘÍLOHA“) dostane číslo podle pořadí mezi přílohami."""
    title_lines = _lines(annex.find(f"{_TITLE}/{_TITLE_LINES}"), notes)
    match = _ANNEX_NUMBER.search(title_lines[0]) if title_lines else None
    heading_lines = [*title_lines[1:], *_lines(annex.find(f"{_TITLE}/{_SUBTITLE}"), notes)]
    contents = annex.find(_ANNEX_CONTENTS)
    return FormexUnit(
        UnitKind.ATTACHMENT,
        number=match.group(1) if match else str(ordinal),
        heading=" ".join(heading_lines),
        content=unit_nodes([] if contents is None else [contents], notes),
    )


def _lines(element: Element | None, notes: FootnoteIndex) -> list[str]:
    if element is None:
        return []
    return [node.text for node in unit_nodes([element], notes)]


def _line(element: Element | None, notes: FootnoteIndex) -> str:
    """Text prvku na jednom řádku (nadpis); chybějící prvek je prázdný text."""
    return " ".join(_lines(element, notes))
