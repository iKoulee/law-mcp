"""
Opravy dat e-Sbírky: výjimky z pravidel chunkeru zapsané jako data.

Oprava míří na jednu jednotku znění (paragraf, článek, přílohu) a říká, co má
v datech najít (`expect`) a co s tím udělat (`operation`). Uplatňuje se při
každém skládání chunků, mezi složením jednotek a jejich dělením na části.

Opravy jednoho aktu jsou v souboru TOML pojmenovaném podle aktu
(`corrections/sb/2004/235.toml`):

    [[correction]]
    id        = "dph-57-cizi-nadpis"
    target    = "§ 57"
    operation = "clear_group_heading"
    expect    = { group_heading = "Nájem nemovité věci" }
    reason    = "§ 57 nepatří pod nadpis § 56a."
    found     = 2026-11-29
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from esbirka_model import EsbirkaChunk, Unit

_CORRECTIONS_KEY = "correction"
_CORRECTION_FIELDS = frozenset({"id", "target", "operation", "expect", "reason", "found"})
_EXPECTATION_FIELDS = frozenset({"group_heading"})
_FILE_SUFFIX = ".toml"


class CorrectionError(ValueError):
    """Soubor oprav nejde přečíst nebo neodpovídá formátu."""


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


class Status(StrEnum):
    """Jak oprava dopadla při skládání chunků."""

    APPLIED = "applied"
    STALE = "stale"  # cíl existuje, ale neodpovídá očekávání
    MISSING = "missing"  # žádná jednotka s označením cíle
    AMBIGUOUS = "ambiguous"  # víc jednotek se stejným označením


@dataclass(frozen=True)
class Outcome:
    """Výsledek jedné opravy."""

    correction: Correction
    status: Status
    found: str = ""  # u zastaralé opravy hodnota, kterou má cíl místo očekávané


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


def review_corrections(
    corrections: Sequence[Correction], chunks: Sequence[EsbirkaChunk]
) -> list[Outcome]:
    """Zjistí z hotových chunků, jak každá oprava dopadla."""
    return [_outcome(correction, chunks) for correction in corrections]


def _outcome(correction: Correction, chunks: Sequence[EsbirkaChunk]) -> Outcome:
    # Části rozdělené jednotky nesou stejné označení, jednotku zastupuje její první část.
    targets = [chunk for chunk in chunks if chunk.label == correction.target and chunk.part == 1]
    if not targets:
        return Outcome(correction, Status.MISSING)
    if len(targets) > 1:
        return Outcome(correction, Status.AMBIGUOUS)
    target = targets[0]
    if correction.id in target.corrections:
        return Outcome(correction, Status.APPLIED)
    return Outcome(correction, Status.STALE, found=target.group_heading)


# ---------------------------------------------------------------------------
# Načítání ze souborů
# ---------------------------------------------------------------------------


class CorrectionSource(Protocol):
    """Zdroj oprav podle aktu."""

    def for_act(self, act: str) -> list[Correction]: ...


class TomlCorrections:
    """Opravy v souborech TOML, jeden soubor na akt (`<root>/sb/2004/235.toml`)."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def for_act(self, act: str) -> list[Correction]:
        path = self._root / f"{act}{_FILE_SUFFIX}"
        if not path.is_file():
            return []
        try:
            return parse_corrections(path.read_text(encoding="utf-8"))
        except CorrectionError as exc:
            raise CorrectionError(f"{path}: {exc}") from exc


def parse_corrections(text: str) -> list[Correction]:
    """Převede obsah souboru oprav na opravy; formát popisuje docstring modulu."""
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise CorrectionError(f"neplatný TOML: {exc}") from exc
    _reject_unknown_fields(document, frozenset({_CORRECTIONS_KEY}))
    entries = document.get(_CORRECTIONS_KEY, [])
    if not isinstance(entries, list):
        raise CorrectionError(f"{_CORRECTIONS_KEY} musí být seznam tabulek [[{_CORRECTIONS_KEY}]]")
    corrections = [_correction(entry, position) for position, entry in enumerate(entries, start=1)]
    _reject_duplicate_ids(corrections)
    return corrections


def _correction(entry: Mapping[str, object], position: int) -> Correction:
    identifier = entry.get("id")
    name = identifier if isinstance(identifier, str) else f"č. {position}"
    try:
        _reject_unknown_fields(entry, _CORRECTION_FIELDS)
        return Correction(
            id=_text(entry, "id"),
            target=_text(entry, "target"),
            operation=_operation(_text(entry, "operation")),
            expect=_expectation(_required(entry, "expect")),
            reason=_text(entry, "reason"),
            found=_day(entry, "found"),
        )
    except CorrectionError as exc:
        raise CorrectionError(f"oprava {name}: {exc}") from exc


def _expectation(value: object) -> Expectation:
    if not isinstance(value, Mapping):
        raise CorrectionError("pole expect musí být tabulka")
    _reject_unknown_fields(value, _EXPECTATION_FIELDS)
    return Expectation(group_heading=_text(value, "group_heading"))


def _operation(name: str) -> Operation:
    try:
        return Operation(name)
    except ValueError:
        known = ", ".join(Operation)
        raise CorrectionError(f"neznámá operace {name!r} (známé: {known})") from None


def _reject_unknown_fields(entry: Mapping[str, object], known: frozenset[str]) -> None:
    unknown = sorted(set(entry) - known)
    if unknown:
        raise CorrectionError(f"neznámé pole: {', '.join(unknown)}")


def _reject_duplicate_ids(corrections: Sequence[Correction]) -> None:
    seen: set[str] = set()
    for correction in corrections:
        if correction.id in seen:
            raise CorrectionError(f"duplicitní ID opravy {correction.id}")
        seen.add(correction.id)


def _required(entry: Mapping[str, object], key: str) -> object:
    if key not in entry:
        raise CorrectionError(f"chybí pole {key}")
    return entry[key]


def _text(entry: Mapping[str, object], key: str) -> str:
    value = _required(entry, key)
    if not isinstance(value, str):
        raise CorrectionError(f"pole {key} musí být text")
    return value


def _day(entry: Mapping[str, object], key: str) -> date:
    value = _required(entry, key)
    # datetime je podtřídou date, datum s časem ale opravě nepatří.
    if type(value) is not date:
        raise CorrectionError(f"pole {key} musí být datum (RRRR-MM-DD)")
    return value
