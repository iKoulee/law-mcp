"""Přehled členění znění: části, hlavy, díly… s rozsahem jednotek pod nimi.

Skládá se z chunků jednoho znění v pořadí dokumentu, takže prvky členění
vycházejí v pořadí, v jakém je text uvádí (nadřazený před podřazenými).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from law_model import Division, OutlineEntry

type ChunkRecord = dict[str, Any]

_FIRST_PART = 1


@dataclass
class _Span:
    """Rozsah jednotek pod prvkem členění, jak se při průchodu chunky rozšiřuje."""

    division: Division
    depth: int
    first_unit: str
    last_unit: str
    unit_count: int = 1

    def extend(self, label: str) -> None:
        self.last_unit = label
        self.unit_count += 1

    def entry(self) -> OutlineEntry:
        return OutlineEntry(
            division=self.division,
            depth=self.depth,
            first_unit=self.first_unit,
            last_unit=self.last_unit,
            unit_count=self.unit_count,
        )


def outline_of(chunks: Sequence[ChunkRecord]) -> list[OutlineEntry]:
    """Prvky členění znění v pořadí dokumentu s jednotkami, které pod ně patří."""
    spans: dict[str, _Span] = {}
    for chunk in chunks:
        if chunk.get("part", _FIRST_PART) != _FIRST_PART:
            continue
        label = chunk["label"]
        # Chunky z formátu 2 členění nenesou.
        for depth, record in enumerate(chunk.get("divisions") or [], start=1):
            division = Division(**record)
            span = spans.get(division.path)
            if span is None:
                spans[division.path] = _Span(division, depth, first_unit=label, last_unit=label)
            else:
                span.extend(label)
    return [span.entry() for span in spans.values()]
