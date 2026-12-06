"""Aliasy aktů: zkratky a ustálené názvy, které text aktu neuvádí („OZ“, „zákoník práce“).

Soubor `aliases.toml` v repozitáři mapuje `act_id` na seznam aliasů. Indexer
ho přenese do metadat databáze, takže databáze je soběstačná i bez repozitáře.
Alias patří jedinému aktu, a to i bez ohledu na velikost písmen a diakritiku,
protože podle něj server akt hledá.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from czech_text import fold

# Aliasy se verzují s kódem: <repozitář>/aliases.toml.
DEFAULT_ALIASES_FILE = Path(__file__).resolve().parent.parent / "aliases.toml"

type Aliases = dict[str, list[str]]  # act_id → aliasy


class AliasError(ValueError):
    """Soubor aliasů nemá očekávaný tvar."""


def read_aliases(path: Path) -> Aliases:
    try:
        with path.open("rb") as stream:
            document = tomllib.load(stream)
    except tomllib.TOMLDecodeError as error:
        raise AliasError(f"{path.name} není platný TOML: {error}") from error
    aliases = {act_id: _names(path, act_id, names) for act_id, names in document.items()}
    _require_unique(path, aliases)
    return aliases


def _names(path: Path, act_id: str, names: Any) -> list[str]:
    if not isinstance(names, list) or not all(_is_name(name) for name in names):
        raise AliasError(f"{path.name}: {act_id} musí mít seznam neprázdných aliasů.")
    return names


def _is_name(name: Any) -> bool:
    return isinstance(name, str) and bool(name.strip())


def _require_unique(path: Path, aliases: Aliases) -> None:
    owners: dict[str, str] = {}
    for act_id, names in aliases.items():
        for name in names:
            owner = owners.setdefault(fold(name), act_id)
            if owner != act_id:
                raise AliasError(f"{path.name}: alias „{name}“ má akt {owner} i {act_id}.")
