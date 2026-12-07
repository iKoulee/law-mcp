"""Označení jednotky, jak ho píše člověk („§ 2079“, „čl. 5“, „příloha č. 2“), jako druh a číslo."""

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
    (UnitKind.ATTACHMENT, re.compile(r"priloha\s*(?:c\.?)?\s*(?P<number>\d+)")),
)
_PREAMBLE = UnitKind.PREAMBLE.value
_ROMAN = re.compile(r"[ivxlcdm]+")


class UnitLabelError(ValueError):
    """Označení nejmenuje paragraf, článek, přílohu ani preambuli."""


@dataclass(frozen=True)
class UnitSelector:
    """Jednotka znění vybraná druhem a číslem; preambule má místo čísla svůj druh."""

    unit: UnitKind
    number: str


def parse_unit_label(text: str) -> UnitSelector:
    folded = fold(text)
    if folded == _PREAMBLE:
        return UnitSelector(UnitKind.PREAMBLE, _PREAMBLE)
    for unit, pattern in _PATTERNS:
        match = pattern.fullmatch(folded)
        if match is not None:
            return UnitSelector(unit, _stored_number(match["number"]))
    raise UnitLabelError(
        f"Označení „{text}“ nejmenuje paragraf (§ 12), článek (čl. 5), "
        "přílohu (příloha č. 2) ani preambuli."
    )


def _stored_number(number: str) -> str:
    """Číslo, jak ho nese chunk: římské číslo článku velkými písmeny, písmeno § malým."""
    if _ROMAN.fullmatch(number):
        return number.upper()
    return number
