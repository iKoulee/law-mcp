"""Testy přehledu členění znění složeného z chunků."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from law_model import Division, OutlineEntry
from outline import outline_of

PART_ONE = Division(path="/dokument/norma/cast_1", label="ČÁST PRVNÍ", heading="OBECNÁ ČÁST")
TITLE_ONE = Division(path="/dokument/norma/cast_1/hlava_1", label="HLAVA I", heading="Úvod")
TITLE_TWO = Division(path="/dokument/norma/cast_1/hlava_2", label="HLAVA II", heading="Osoby")


def unit_chunk(label: str, *divisions: Division, part: int = 1) -> dict[str, Any]:
    """Chunk, jak ho nese soubor chunků: členění jako slovníky."""
    return {
        "label": label,
        "part": part,
        "divisions": [asdict(division) for division in divisions],
    }


def test_division_spans_the_units_below_it() -> None:
    chunks = [unit_chunk("§ 1", PART_ONE), unit_chunk("§ 2", PART_ONE)]

    assert outline_of(chunks) == [
        OutlineEntry(division=PART_ONE, depth=1, first_unit="§ 1", last_unit="§ 2", unit_count=2)
    ]


def test_divisions_come_in_document_order_with_their_depth() -> None:
    chunks = [
        unit_chunk("§ 1", PART_ONE, TITLE_ONE),
        unit_chunk("§ 2", PART_ONE, TITLE_TWO),
        unit_chunk("§ 3", PART_ONE, TITLE_TWO),
    ]

    assert [(entry.division, entry.depth) for entry in outline_of(chunks)] == [
        (PART_ONE, 1),
        (TITLE_ONE, 2),
        (TITLE_TWO, 2),
    ]


def test_parts_of_a_split_unit_count_once() -> None:
    chunks = [unit_chunk("§ 1", PART_ONE), unit_chunk("§ 1", PART_ONE, part=2)]

    assert outline_of(chunks)[0].unit_count == 1


def test_unit_outside_any_division_is_in_no_entry() -> None:
    chunks = [unit_chunk("Příloha č. 1"), unit_chunk("§ 1", PART_ONE)]

    assert outline_of(chunks) == [
        OutlineEntry(division=PART_ONE, depth=1, first_unit="§ 1", last_unit="§ 1", unit_count=1)
    ]


def test_version_without_divisions_has_an_empty_outline() -> None:
    assert outline_of([unit_chunk("§ 1"), unit_chunk("§ 2")]) == []


def test_chunk_without_divisions_from_an_older_format_is_in_no_entry() -> None:
    assert outline_of([{"label": "§ 1", "part": 1}]) == []
