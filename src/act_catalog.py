"""Katalog všech aktů zdroje: i těch, které se nevektorizují, a toho, který akt který mění.

Index nese jen akty v rozsahu (předpisy, smlouvy). Katalog zná i novely, zrušené
předpisy a akty jiných druhů, aby server uměl říct, co takový akt je, který akt
mění, kterými novelami vzniklo znění a kdy která novela změnila kterou jednotku;
u aktů EU i opravy jejich českého textu a dny, od kterých se použijí.
Zapisují ho `esbirka_load.py acts` a `eurlex_load.py`, do metadat databáze
ho přenáší indexer (`--acts`).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from law_model import (
    Act,
    Amendment,
    ApplicationDay,
    ApplicationKind,
    Correction,
    Repeal,
    UnitChange,
    UnitChangeKind,
    UnitKind,
)

FORMAT_VERSION = 4
# Formát 1 ještě neznal zrušení aktů, formát 2 změny jednotek, formát 3 opravy a dny
# použitelnosti; čtou se jako katalog bez nich.
READABLE_FORMAT_VERSIONS = (1, 2, 3, FORMAT_VERSION)


class ActCatalogFileError(ValueError):
    """Soubor není katalog aktů v tomto formátu."""


@dataclass(frozen=True)
class ActCatalog:
    source_system: str
    acts: list[Act]
    amendments: list[Amendment]
    repeals: list[Repeal] = field(default_factory=list)  # zrušené akty katalogu
    unit_changes: list[UnitChange] = field(default_factory=list)  # historie jednotek aktů
    corrections: list[Correction] = field(default_factory=list)  # opravy textu aktů
    application_days: list[ApplicationDay] = field(default_factory=list)  # odložené použití


def write_act_catalog(path: Path, catalog: ActCatalog) -> None:
    document = {
        "format_version": FORMAT_VERSION,
        "source_system": catalog.source_system,
        "acts": [asdict(act) for act in catalog.acts],
        "amendments": [asdict(amendment) for amendment in catalog.amendments],
        "repeals": [asdict(repeal) for repeal in catalog.repeals],
        "unit_changes": [asdict(change) for change in catalog.unit_changes],
        "corrections": [asdict(correction) for correction in catalog.corrections],
        "application_days": [asdict(day) for day in catalog.application_days],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")


def read_act_catalog(path: Path) -> ActCatalog:
    try:
        document: Any = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ActCatalogFileError(f"{path.name} není platný JSON: {error}") from error
    if not isinstance(document, dict) or document.get("format_version") not in (
        READABLE_FORMAT_VERSIONS
    ):
        raise ActCatalogFileError(f"{path.name} není katalog aktů ve formátu {FORMAT_VERSION}.")
    try:
        return ActCatalog(
            source_system=document["source_system"],
            acts=[Act(**entry) for entry in document["acts"]],
            amendments=[Amendment(**entry) for entry in document["amendments"]],
            repeals=[Repeal(**entry) for entry in document.get("repeals", [])],
            unit_changes=[_unit_change(entry) for entry in document.get("unit_changes", [])],
            corrections=[Correction(**entry) for entry in document.get("corrections", [])],
            application_days=[
                _application_day(entry) for entry in document.get("application_days", [])
            ],
        )
    except (KeyError, TypeError) as error:
        raise ActCatalogFileError(f"V katalogu {path.name} chybí údaj: {error}") from error
    except ValueError as error:
        raise ActCatalogFileError(f"Katalog {path.name} má neplatný údaj: {error}") from error


def _unit_change(entry: dict[str, Any]) -> UnitChange:
    return UnitChange(
        **{**entry, "unit": UnitKind(entry["unit"]), "kind": UnitChangeKind(entry["kind"])}
    )


def _application_day(entry: dict[str, Any]) -> ApplicationDay:
    return ApplicationDay(**{**entry, "kind": ApplicationKind(entry["kind"])})
