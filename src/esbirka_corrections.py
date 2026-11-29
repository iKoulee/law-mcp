"""
Opravy dat e-Sbírky: výjimky z pravidel chunkeru zapsané jako data.

Oprava míří na jednu jednotku znění (paragraf, článek, přílohu) a říká, co má
v datech najít (`expect`) a co s tím udělat (`operation`). Uplatňuje se při
každém skládání chunků, mezi složením jednotek a jejich dělením na části.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum

from esbirka_model import Unit


class Operation(StrEnum):
    """Co oprava s jednotkou udělá."""

    CLEAR_GROUP_HEADING = "clear_group_heading"


@dataclass(frozen=True)
class Expectation:
    """Stav jednotky, pro který byla oprava napsaná."""

    group_heading: str

    def holds_for(self, unit: Unit) -> bool:
        return unit.group_heading == self.group_heading


@dataclass(frozen=True)
class Correction:
    """Jedna oprava jedné jednotky aktu."""

    id: str
    target: str  # označení jednotky, např. "§ 57"
    operation: Operation
    expect: Expectation
    reason: str
    found: date  # kdy byla chyba zjištěna


def _clear_group_heading(unit: Unit) -> Unit:
    return replace(unit, group_heading="")


_OPERATIONS: dict[Operation, Callable[[Unit], Unit]] = {
    Operation.CLEAR_GROUP_HEADING: _clear_group_heading,
}


def apply_corrections(units: Sequence[Unit], corrections: Sequence[Correction]) -> list[Unit]:
    """Vrátí jednotky s uplatněnými opravami.

    Oprava se uplatní, jen když má právě jeden cíl a ten odpovídá jejímu očekávání.
    Jinak data nemění; proč se neuplatnila, říká `review_corrections`.
    """
    corrected = list(units)
    for correction in corrections:
        positions = [i for i, unit in enumerate(corrected) if unit.label == correction.target]
        if len(positions) != 1:
            continue
        position = positions[0]
        if not correction.expect.holds_for(corrected[position]):
            continue
        corrected[position] = _applied(correction, corrected[position])
    return corrected


def _applied(correction: Correction, unit: Unit) -> Unit:
    changed = _OPERATIONS[correction.operation](unit)
    return replace(changed, corrections=(*unit.corrections, correction.id))
