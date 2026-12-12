"""Chunky jednoho znění aktu EU z jednotek textu Formexu (`eurlex_formex`).

ID chunku je znění a pododdíl, jak ho jmenuje EUR-Lex: `…/2024-10-18/art_5a`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from chunk import UnitChunk, breadcrumb, require_unique_ids
from eurlex_formex import FormexUnit
from eurlex_model import eli_path, official_journal_version_id, version_eli
from formex_markup import FormexNode
from law_model import ActVersion, UnitKind
from unit_splitting import MAX_CHUNK_CHARS, PlannedPart, chunk_parts, part_id

# Zdroj chunků v poli `source`: „EUR-Lex eu/reg/2014/910/2024-10-18“.
_SOURCE_NAME = "EUR-Lex"
_LINE_SEPARATOR = "\n"
_FILE_NAME_SEPARATOR = "_"
_CHUNK_FILE_SUFFIX = ".json"
# Jméno, které souboru chunků dává `chunk_file_name`: druh_rok_číslo_znění.json
CHUNK_FILE_NAME = re.compile(r"[a-z_]+_\d{4}_\d+_(?:\d{4}-\d{2}-\d{2}|oj)\.json")
# Značka poznámky v textu i v jejím seznamu: „1)“, „*)“.
_FOOTNOTE_MARK_END = ")"


@dataclass(frozen=True)
class _UnitNaming:
    """Jak se jednotka daného druhu jmenuje v ID chunku a v textu."""

    subdivision: str  # předpona pododdílu v ID: "art_"
    label: str  # označení s místem pro číslo: "Čl. {number}"


_NAMING = {
    UnitKind.ARTICLE: _UnitNaming("art_", "Čl. {number}"),
    UnitKind.ATTACHMENT: _UnitNaming("anx_", "Příloha {number}"),
    UnitKind.RECITAL: _UnitNaming("rct_", "bod {number} odůvodnění"),
}


def build_chunks(
    version: ActVersion, units: Sequence[FormexUnit], max_chars: int = MAX_CHUNK_CHARS
) -> list[UnitChunk]:
    """Chunky jednotek znění v daném pořadí.

    Jednotka, jejíž záhlaví a text by přesáhly `max_chars`, se rozdělí na části po odstavcích.
    Dvě jednotky se stejným ID jsou `DuplicateChunkIdError`.
    """
    chunks = [
        chunk
        for unit in units
        for chunk in chunk_parts(
            PlannedPart.whole(unit.content, unit.content),
            max_chars,
            partial(_chunk, version, unit),
        )
    ]
    require_unique_ids(chunks)
    return chunks


def chunk_file_name(version: ActVersion) -> str:
    """Soubor chunků znění: `eu/reg/2014/910/2024-10-18` → `reg_2014_910_2024-10-18.json`."""
    name = eli_path(version.version_id).replace("/", _FILE_NAME_SEPARATOR)
    return f"{name}{_CHUNK_FILE_SUFFIX}"


def _chunk(version: ActVersion, unit: FormexUnit, part: PlannedPart[FormexNode]) -> UnitChunk:
    naming = _NAMING[unit.unit]
    return UnitChunk(
        id=part_id(f"{version.version_id}/{naming.subdivision}{unit.number}", part),
        number=unit.number,
        heading=unit.heading,
        text=_LINE_SEPARATOR.join(node.text for node in part.content),
        breadcrumb=breadcrumb(unit.divisions),
        source=f"{_SOURCE_NAME} {version.version_id}",
        eli=version_eli(_text_version_id(version, unit)),
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        unit=unit.unit.value,
        label=naming.label.format(number=unit.number),
        divisions=list(unit.divisions),
        footnotes=_footnotes(part.members),
        part=part.number,
        part_count=part.count,
    ).sealed()


def _text_version_id(version: ActVersion, unit: FormexUnit) -> str:
    """Znění, ve kterém text jednotky vyšel: body odůvodnění nese jen text v Úředním věstníku."""
    if unit.unit is UnitKind.RECITAL:
        return official_journal_version_id(version.act_id)
    return version.version_id


def _footnotes(nodes: Sequence[FormexNode]) -> list[str]:
    """Poznámky, na které řádky odkazují, se značkou z textu; každá jednou, v pořadí odkazů."""
    footnotes = dict.fromkeys(footnote for node in nodes for footnote in node.footnotes)
    return [f"{footnote.mark}{_FOOTNOTE_MARK_END} {footnote.text}" for footnote in footnotes]
