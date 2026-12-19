"""Označení jednotky, jak ho píše člověk („§ 2079“, „čl. 5“, „příloha č. 2“,
„bod 12 odůvodnění“, „bod 1.1.3“, „celý text“), jako druh a číslo."""

from __future__ import annotations

import re
from dataclasses import dataclass

from czech_text import fold
from law_model import UnitKind

_NUMBER = r"(?P<number>\d+[a-z]*|[ivxlcdm]+)"
# Vzory se porovnávají s označením bez diakritiky a malými písmeny.
_PATTERNS = (
    (UnitKind.PARAGRAPH, re.compile(r"(?:§|par\.?|paragraf)?\s*(?P<number>\d+[a-z]*)")),
    (UnitKind.ARTICLE, re.compile(rf"(?:cl\.?|clanek)\s*{_NUMBER}")),
    # Přílohy aktů EU mají římská čísla do desítek; bez C, D a M, aby „c.“ zůstalo zkratkou „č.“.
    (UnitKind.ATTACHMENT, re.compile(r"priloha\s*(?:c\.?)?\s*(?P<number>\d+|[ivxl]+)")),
    # „bod 12 odůvodnění“, „12. bod odůvodnění“
    (UnitKind.RECITAL, re.compile(r"(?:bod\s*)?(?P<number>\d+)\.?\s*(?:bod\s*)?oduvodneni")),
    # „bod odůvodnění 12“, „odůvodnění 12“
    (UnitKind.RECITAL, re.compile(r"(?:bod\s*)?oduvodneni\s*(?P<number>\d+)")),
    # „bod 1.1.3“: číslovaný bod kapitoly (ADR, RID); číslo s tečkami ho odliší od paragrafu
    (UnitKind.POINT, re.compile(r"(?:bod\s*)?(?P<number>\d+(?:\.\d+)+)")),
)
_PREAMBLE = UnitKind.PREAMBLE.value
_WHOLE_TEXT_LABEL = "celý text"
# Jednotky bez čísla: označení bez diakritiky a malými písmeny → druh, který je i číslem.
_UNNUMBERED = {
    _PREAMBLE: UnitKind.PREAMBLE,
    fold(_WHOLE_TEXT_LABEL): UnitKind.WHOLE_TEXT,
}
_ATTACHMENT = UnitKind.ATTACHMENT.value
# Nečíslovanou přílohu zdroje číslují pořadím; jediná příloha aktu je tedy první.
_UNNUMBERED_ATTACHMENT = "1"
_ROMAN = re.compile(r"[ivxlcdm]+")
_POINT_SEPARATOR = "."


class UnitLabelError(ValueError):
    """Označení nejmenuje paragraf, článek, přílohu, bod, preambuli ani celý text."""


@dataclass(frozen=True)
class UnitSelector:
    """Jednotka znění vybraná druhem a číslem; preambule a celý text mají místo čísla svůj druh."""

    unit: UnitKind
    number: str


def parse_unit_label(text: str) -> UnitSelector:
    folded = fold(text)
    if folded in _UNNUMBERED:
        kind = _UNNUMBERED[folded]
        return UnitSelector(kind, kind.value)
    if folded == _ATTACHMENT:
        return UnitSelector(UnitKind.ATTACHMENT, _UNNUMBERED_ATTACHMENT)
    for unit, pattern in _PATTERNS:
        match = pattern.fullmatch(folded)
        if match is not None:
            return UnitSelector(unit, _stored_number(match["number"]))
    raise UnitLabelError(
        f"Označení „{text}“ nejmenuje paragraf (§ 12), článek (čl. 5), "
        "přílohu (příloha č. 2, příloha I), bod odůvodnění (bod 12 odůvodnění), "
        "bod kapitoly (bod 1.1.3), preambuli ani celý text."
    )


def unit_label(selector: UnitSelector) -> str:
    """Označení jednotky, jak ho píše člověk a jak ho čte `parse_unit_label`."""
    number = selector.number
    match selector.unit:
        case UnitKind.PARAGRAPH:
            return f"§ {number}"
        case UnitKind.ARTICLE:
            return f"čl. {number}"
        case UnitKind.ATTACHMENT if _ROMAN.fullmatch(number.lower()):
            return f"příloha {number}"
        case UnitKind.ATTACHMENT:
            return f"příloha č. {number}"
        case UnitKind.RECITAL:
            return f"bod {number} odůvodnění"
        case UnitKind.PREAMBLE:
            return _PREAMBLE
        case UnitKind.WHOLE_TEXT:
            return _WHOLE_TEXT_LABEL
        case UnitKind.POINT:
            return f"bod {number}"


def enclosing_point(selector: UnitSelector) -> UnitSelector | None:
    """Bod, ve kterém vnořený bod leží (bod 1.1.3.6 → bod 1.1.3); None u jiné jednotky."""
    if selector.unit is not UnitKind.POINT:
        return None
    enclosing = selector.number.rpartition(_POINT_SEPARATOR)[0]
    if _POINT_SEPARATOR not in enclosing:
        return None
    return UnitSelector(UnitKind.POINT, enclosing)


def _stored_number(number: str) -> str:
    """Číslo, jak ho nese chunk: římské číslo velkými písmeny, písmeno § malým."""
    if _ROMAN.fullmatch(number):
        return number.upper()
    return number
