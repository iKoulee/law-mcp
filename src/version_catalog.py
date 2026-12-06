"""Katalog znění, která zdroj vyhlašuje, s jejich platností.

Soubory chunků nesou jen znění v rozsahu. Znění, které z rozsahu vypadlo
(novela ukončila jeho účinnost), zůstává v databázi jako historie a jeho
konec účinnosti se dozví jen z katalogu. Znění, které katalog nezná, zdroj
stáhl (zrušené vyhlášení) a v databázi zůstat nemá.

Soubor katalogu je JSON objekt `{"format_version": 1, "source_system": "esbirka",
"versions": [{"version_id": …, "valid_from": …, "valid_to": …}, …]}`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from law_model import ActVersion

FORMAT_VERSION = 1

# Zdroj stahuje vyhlášení jen výjimečně. Katalog, podle kterého by zmizelo víc znění, než
# kolik dovolují obě meze, je spíš neúplný (oříznutý soubor, změna kódu stavu vyhlášení)
# a indexer by podle něj smazal velkou část databáze.
WITHDRAWAL_ALLOWANCE = 10  # tolik znění smí zmizet vždy
MAX_WITHDRAWN_SHARE = 0.05  # víc jen do tohoto podílu známých znění


class CatalogFileError(ValueError):
    """Soubor katalogu nemá očekávaný formát."""


class ImplausibleCatalogError(ValueError):
    """Katalog je zjevně neúplný: nevede žádné znění, nebo by smazal velkou část známých."""


@dataclass(frozen=True)
class Validity:
    """Účinnost znění od a do (ISO data; None = bez omezení)."""

    valid_from: str
    valid_to: str | None


@dataclass(frozen=True)
class CatalogReview:
    """Známá znění, která katalog vede jinak, a znění, která už nevede."""

    revalidated: list[ActVersion]  # s platností z katalogu
    withdrawn: list[ActVersion]


@dataclass(frozen=True)
class VersionCatalog:
    """Všechna znění, která zdroj vyhlašuje, a jejich platnost."""

    source_system: str  # "esbirka"
    versions: Mapping[str, Validity]  # version_id → platnost

    def review(self, known: Iterable[ActVersion], *, allowed_withdrawals: int = 0) -> CatalogReview:
        """Porovná známá znění zdroje s katalogem.

        Zjevně neúplný katalog odmítne (`ImplausibleCatalogError`), aby podle něj nikdo
        nesmazal většinu databáze. `allowed_withdrawals` povolí smazat víc znění, než
        dovolují meze, když zdroj opravdu stáhl víc vyhlášení naráz.
        """
        if not self.versions:
            raise ImplausibleCatalogError(
                f"Katalog zdroje {self.source_system} nevede žádné znění."
            )
        known = list(known)
        withdrawn = [version for version in known if version.version_id not in self.versions]
        _require_plausible_withdrawal(len(withdrawn), len(known), allowed_withdrawals)
        return CatalogReview(
            revalidated=[
                replace(version, valid_from=validity.valid_from, valid_to=validity.valid_to)
                for version in known
                if version.version_id in self.versions
                and (validity := self.versions[version.version_id]) != _validity(version)
            ],
            withdrawn=withdrawn,
        )


def _require_plausible_withdrawal(withdrawn: int, known: int, allowed: int) -> None:
    if withdrawn <= max(WITHDRAWAL_ALLOWANCE, allowed):
        return
    if withdrawn <= MAX_WITHDRAWN_SHARE * known:
        return
    raise ImplausibleCatalogError(
        f"Podle katalogu by zmizelo {withdrawn} z {known} známých znění. "
        "Katalog je nejspíš neúplný; zkontroluj ho a vytvoř znovu krokem esbirka_load.py chunk. "
        f"Jestli e-Sbírka opravdu stáhla tolik vyhlášení, spusť indexer "
        f"s --allow-withdrawals {withdrawn}."
    )


def _validity(version: ActVersion) -> Validity:
    return Validity(valid_from=version.valid_from, valid_to=version.valid_to)


def write_catalog(path: Path, catalog: VersionCatalog) -> None:
    document = {
        "format_version": FORMAT_VERSION,
        "source_system": catalog.source_system,
        "versions": [
            {"version_id": version_id, "valid_from": v.valid_from, "valid_to": v.valid_to}
            for version_id, v in sorted(catalog.versions.items())
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")


def read_catalog(path: Path) -> VersionCatalog:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogFileError(f"{path.name} není platný JSON: {error}") from error
    if not isinstance(document, dict) or document.get("format_version") != FORMAT_VERSION:
        raise CatalogFileError(f"{path.name} není katalog znění ve formátu {FORMAT_VERSION}.")
    try:
        return VersionCatalog(
            source_system=document["source_system"],
            versions={
                entry["version_id"]: Validity(
                    valid_from=entry["valid_from"], valid_to=entry["valid_to"]
                )
                for entry in document["versions"]
            },
        )
    except (KeyError, TypeError) as error:
        raise CatalogFileError(f"V katalogu {path.name} chybí údaj: {error}") from error
