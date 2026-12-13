"""Katalog všech aktů zdroje: i těch, které se nevektorizují, a toho, který akt který mění.

Index nese jen akty v rozsahu (předpisy, smlouvy). Katalog zná i novely, zrušené
předpisy a akty jiných druhů, aby server uměl říct, co takový akt je, který akt
mění a kterými novelami vzniklo znění. Zapisuje ho `esbirka_load.py acts`, do
metadat databáze ho přenáší indexer (`--acts`).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from law_model import Act, Amendment, Repeal

FORMAT_VERSION = 2
# Formát 1 ještě neznal zrušení aktů; čte se jako katalog bez nich.
READABLE_FORMAT_VERSIONS = (1, FORMAT_VERSION)


class ActCatalogFileError(ValueError):
    """Soubor není katalog aktů v tomto formátu."""


@dataclass(frozen=True)
class ActCatalog:
    source_system: str
    acts: list[Act]
    amendments: list[Amendment]
    repeals: list[Repeal] = field(default_factory=list)  # zrušené akty katalogu


def write_act_catalog(path: Path, catalog: ActCatalog) -> None:
    document = {
        "format_version": FORMAT_VERSION,
        "source_system": catalog.source_system,
        "acts": [asdict(act) for act in catalog.acts],
        "amendments": [asdict(amendment) for amendment in catalog.amendments],
        "repeals": [asdict(repeal) for repeal in catalog.repeals],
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
        )
    except (KeyError, TypeError) as error:
        raise ActCatalogFileError(f"V katalogu {path.name} chybí údaj: {error}") from error
