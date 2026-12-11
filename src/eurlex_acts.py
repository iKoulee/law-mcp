"""Seznam aktů EU, které se indexují: ručně vedený soubor `eurlex_acts.toml`.

Akt se jmenuje číslem CELEX (`32014R0910`), pod kterým ho vede Cellar. Pořadí
seznamu se zachová, aby se akty stahovaly v pořadí, v jakém je člověk zapsal.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

# Sektor 3 (legislativa), rok, druh (R nařízení, L směrnice, D rozhodnutí) a číslo.
_ACT_CELEX = re.compile(r"3\d{4}[RLD]\d{4}")
_LIST_KEY = "acts"
# Seznam se verzuje s kódem: <repozitář>/eurlex_acts.toml.
DEFAULT_ACT_LIST_FILE = Path(__file__).resolve().parent.parent / "eurlex_acts.toml"


class ActListError(ValueError):
    """Seznam aktů EU nemá očekávaný tvar."""


def read_act_list(path: Path) -> list[str]:
    """Čísla CELEX aktů ze seznamu, v jeho pořadí."""
    celexes = _listed(path)
    if not celexes:
        raise ActListError(f"{path.name} nevede žádný akt.")
    listed: set[str] = set()
    for celex in celexes:
        if not _ACT_CELEX.fullmatch(celex):
            raise ActListError(
                f"{path.name}: {celex} není číslo CELEX nařízení, směrnice ani rozhodnutí."
            )
        if celex in listed:
            raise ActListError(f"{path.name}: {celex} je v seznamu dvakrát.")
        listed.add(celex)
    return celexes


def _listed(path: Path) -> list[str]:
    try:
        with path.open("rb") as stream:
            document = tomllib.load(stream)
    except tomllib.TOMLDecodeError as error:
        raise ActListError(f"{path.name} není platný TOML: {error}") from error
    celexes: Any = document.get(_LIST_KEY)
    if not isinstance(celexes, list) or not all(isinstance(celex, str) for celex in celexes):
        raise ActListError(f"{path.name} musí mít seznam čísel CELEX `{_LIST_KEY}`.")
    return celexes
