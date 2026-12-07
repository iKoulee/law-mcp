"""Srovnání jednotek dvou znění téhož aktu: co přibylo, co zmizelo a co se změnilo.

Jednotky se párují podle označení; když znění nese víc jednotek stejného
označení (články v přílohách smlouvy), páruje se podle pořadí. Jednotka se
změnila, když se liší otisk obsahu kterékoli její části nebo počet částí.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

type PartRow = Mapping[str, Any]  # label, part, content_hash
type _UnitKey = tuple[str, int]  # označení a kolikátá jednotka toho označení ve znění


@dataclass(frozen=True)
class UnitChanges:
    """Označení jednotek, které se mezi dvěma zněními liší."""

    added: list[str]
    removed: list[str]
    changed: list[str]

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.changed)


def compare_units(old: Sequence[PartRow], new: Sequence[PartRow]) -> UnitChanges:
    """Jednotky nového znění proti starému, v pořadí, v jakém je uvádí nové znění."""
    old_units = _units(old)
    new_units = _units(new)
    return UnitChanges(
        added=[label for label, occurrence in new_units if (label, occurrence) not in old_units],
        removed=[label for label, occurrence in old_units if (label, occurrence) not in new_units],
        changed=[
            label
            for (label, occurrence), hashes in new_units.items()
            if old_units.get((label, occurrence), hashes) != hashes
        ],
    )


def _units(parts: Sequence[PartRow]) -> dict[_UnitKey, list[str]]:
    """Otisky částí každé jednotky v pořadí dokumentu."""
    units: dict[_UnitKey, list[str]] = {}
    occurrences: dict[str, int] = {}
    for row in parts:
        label = row["label"]
        if row["part"] == 1:
            occurrences[label] = occurrences.get(label, 0) + 1
        units.setdefault((label, occurrences[label]), []).append(row["content_hash"])
    return units
