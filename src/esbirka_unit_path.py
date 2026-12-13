"""Jednotka znění podle cesty uzlu e-Sbírky.

IRI fragmentu nese cestu uzlu ve znění (`…/dokument/norma/cast_1/par_115/odst_2`).
Jednotku, ve které uzel leží, určí první segment paragrafu nebo článku, jinak
první segment přílohy: článek v příloze je článek, paragraf v článku čisté
novely je článek. Číslo je zbytek segmentu (`par_2549a` → `2549a`), takže
jednotka nezávisí na znění ani na přečíslování částí a hlav nad ní.
"""

from __future__ import annotations

from dataclasses import dataclass

from law_model import UnitKind

_ARTICLE_MARKERS = (("par_", UnitKind.PARAGRAPH), ("cl_", UnitKind.ARTICLE))
_ATTACHMENT_MARKER = "priloha_"


@dataclass(frozen=True)
class UnitPosition:
    """Jednotka, ve které uzel leží, a jestli je uzel jednotkou samou."""

    unit: UnitKind
    number: str
    is_whole_unit: bool


def unit_position(node_path: str) -> UnitPosition | None:
    """Cesta uzlu za `/dokument/` → jednotka; None, když uzel neleží v žádné jednotce."""
    segments = node_path.split("/")
    found = _article_segment(segments) or _attachment_segment(segments)
    if found is None:
        return None
    position, unit, number = found
    return UnitPosition(unit, number, is_whole_unit=position == len(segments) - 1)


def _article_segment(segments: list[str]) -> tuple[int, UnitKind, str] | None:
    for position, segment in enumerate(segments):
        for marker, unit in _ARTICLE_MARKERS:
            if segment.startswith(marker):
                return position, unit, segment.removeprefix(marker)
    return None


def _attachment_segment(segments: list[str]) -> tuple[int, UnitKind, str] | None:
    for position, segment in enumerate(segments):
        if segment.startswith(_ATTACHMENT_MARKER):
            return position, UnitKind.ATTACHMENT, segment.removeprefix(_ATTACHMENT_MARKER)
    return None
