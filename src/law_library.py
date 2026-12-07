"""Čtecí strana databáze: co server o zákonech ví a jak to najde.

Spojuje metadata (akty, znění, členění, aliasy), tabulku chunků a způsob
hledání. Vrací doménové objekty; jak se ukážou čtenáři, řeší `law_presentation`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from act_lookup import ActFinder
from czech_text import contains_words
from law_model import Act, ActVersion, OutlineEntry, effective_version
from law_search import Hit, SearchMethod, SearchScope
from unit_label import parse_unit_label
from version_changes import UnitChanges, compare_units

type ChunkRow = dict[str, Any]


class LibraryCatalog(Protocol):
    """Co čtecí strana potřebuje z metadat."""

    def acts(self) -> list[Act]: ...

    def aliases(self) -> dict[str, list[str]]: ...

    def versions(self, act_id: str) -> list[ActVersion]: ...

    def outline(self, version_id: str) -> list[OutlineEntry]: ...

    def versions_starting_between(self, after: str, until: str) -> list[ActVersion]: ...

    def versions_effective_on(self, day: str) -> list[ActVersion]: ...

    def version_count(self) -> int: ...

    def data_date(self) -> str | None: ...


class LibraryChunks(Protocol):
    """Co čtecí strana potřebuje z tabulky chunků mimo hledání."""

    def unit_rows(self, version_id: str, unit: str, number: str) -> list[ChunkRow]: ...

    def version_parts(self, version_id: str) -> list[ChunkRow]: ...


class NoEffectiveVersionError(LookupError):
    """Databáze nemá znění aktu účinné k danému dni."""

    def __init__(self, act: Act, day: date, versions: list[ActVersion]) -> None:
        super().__init__(f"Akt {act.citation} nemá v databázi znění účinné k {day.isoformat()}.")
        self.act = act
        self.day = day
        self.versions = versions  # znění, která databáze má


@dataclass(frozen=True)
class ActOnDay:
    """Akt a jeho znění účinné ke dni; None, když databáze takové znění nemá."""

    act: Act
    version: ActVersion | None


@dataclass(frozen=True)
class Provision:
    """Jednotka znění (paragraf, článek…) se všemi svými částmi v pořadí dokumentu."""

    act: Act
    version: ActVersion
    rows: list[ChunkRow]


@dataclass(frozen=True)
class Structure:
    """Členění znění aktu: části, hlavy, díly… s rozsahem jednotek."""

    act: Act
    version: ActVersion
    entries: list[OutlineEntry]


@dataclass(frozen=True)
class SearchResult:
    """Nalezené chunky; `act` je akt, na který se hledání omezilo."""

    act: Act | None
    hits: list[Hit]


@dataclass(frozen=True)
class ActChanges:
    """Co se v aktu změnilo mezi dvěma dny."""

    act: Act
    old: ActVersion | None  # znění účinné k počátečnímu dni
    new: ActVersion | None  # znění účinné ke konečnému dni
    versions: list[ActVersion]  # znění, jejichž účinnost začala mezi oběma dny
    units: UnitChanges | None  # None, když databáze nemá obě znění


@dataclass(frozen=True)
class Overview:
    """Kolik toho databáze má a k jakému dni jsou její data jistě aktuální."""

    acts: int
    versions: int
    data_date: str | None


class LawLibrary:
    """Dotazy serveru nad metadaty, tabulkou chunků a zvoleným způsobem hledání."""

    def __init__(
        self, catalog: LibraryCatalog, chunks: LibraryChunks, search: SearchMethod
    ) -> None:
        self._catalog = catalog
        self._chunks = chunks
        self._search = search

    def find_acts(self, query: str, day: date) -> list[ActOnDay]:
        """Akty, které dotaz jmenuje, každý se zněním účinným ke dni."""
        return [
            ActOnDay(act, effective_version(self._catalog.versions(act.act_id), day))
            for act in self._finder().find(query)
        ]

    def provision(self, act_reference: str, unit_label: str, day: date) -> Provision:
        """Jednotka aktu ve znění účinném ke dni; prázdné řádky, když ji znění nemá."""
        selector = parse_unit_label(unit_label)
        act, version = self._effective(act_reference, day)
        rows = self._chunks.unit_rows(version.version_id, selector.unit, selector.number)
        return Provision(act=act, version=version, rows=rows)

    def structure(self, act_reference: str, day: date, heading: str = "") -> Structure:
        """Členění znění účinného ke dni; s nadpisem jen prvky, které ho obsahují, a jejich předci."""
        act, version = self._effective(act_reference, day)
        entries = self._catalog.outline(version.version_id)
        if heading.strip():
            entries = _matching_with_ancestors(entries, heading)
        return Structure(act=act, version=version, entries=entries)

    def search(
        self, query: str, day: date, limit: int, act_reference: str | None = None
    ) -> SearchResult:
        """Nejlepší chunky ve zněních účinných ke dni, případně jen v jednom aktu."""
        act = self._finder().resolve(act_reference) if act_reference else None
        act_id = act.act_id if act else None
        scope = SearchScope(day=day, act_id=act_id, superseded=self._superseded(day, act_id))
        return SearchResult(act=act, hits=self._search.search(query, scope, limit))

    def act_changes(self, act_reference: str, since: date, until: date) -> ActChanges:
        """Znění aktu, která začala platit mezi dny, a jednotky, které se mezi nimi liší."""
        act = self._finder().resolve(act_reference)
        versions = self._catalog.versions(act.act_id)
        old = effective_version(versions, since)
        new = effective_version(versions, until)
        return ActChanges(
            act=act,
            old=old,
            new=new,
            versions=[version for version in versions if _starts_between(version, since, until)],
            units=self._unit_changes(old, new),
        )

    def new_versions(self, since: date, until: date) -> list[ActOnDay]:
        """Znění všech aktů, jejichž účinnost začala po dni `since` a nejpozději dnem `until`."""
        acts = {act.act_id: act for act in self._catalog.acts()}
        return [
            ActOnDay(acts[version.act_id], version)
            for version in self._catalog.versions_starting_between(
                since.isoformat(), until.isoformat()
            )
        ]

    def overview(self) -> Overview:
        return Overview(
            acts=len(self._catalog.acts()),
            versions=self._catalog.version_count(),
            data_date=self._catalog.data_date(),
        )

    def _unit_changes(self, old: ActVersion | None, new: ActVersion | None) -> UnitChanges | None:
        if old is None or new is None:
            return None
        return compare_units(
            self._chunks.version_parts(old.version_id), self._chunks.version_parts(new.version_id)
        )

    def _effective(self, act_reference: str, day: date) -> tuple[Act, ActVersion]:
        act = self._finder().resolve(act_reference)
        versions = self._catalog.versions(act.act_id)
        version = effective_version(versions, day)
        if version is None:
            raise NoEffectiveVersionError(act, day, versions)
        return act, version

    def _superseded(self, day: date, act_id: str | None) -> frozenset[str]:
        """Znění účinná ke dni, před kterými má přednost jiné znění téhož aktu."""
        candidates = (
            self._catalog.versions(act_id)
            if act_id
            else self._catalog.versions_effective_on(day.isoformat())
        )
        return _superseded_on(candidates, day)

    def _finder(self) -> ActFinder:
        return ActFinder(self._catalog.acts(), self._catalog.aliases())


def _superseded_on(versions: Sequence[ActVersion], day: date) -> frozenset[str]:
    by_act: dict[str, list[ActVersion]] = {}
    for version in versions:
        if version.is_effective_on(day):
            by_act.setdefault(version.act_id, []).append(version)
    superseded: set[str] = set()
    for effective in by_act.values():
        chosen = effective_version(effective, day)
        superseded.update(version.version_id for version in effective if version != chosen)
    return frozenset(superseded)


def _starts_between(version: ActVersion, since: date, until: date) -> bool:
    return since.isoformat() < version.valid_from <= until.isoformat()


def _matching_with_ancestors(entries: Sequence[OutlineEntry], heading: str) -> list[OutlineEntry]:
    """Prvky členění, jejichž označení a název obsahují slova nadpisu, i s jejich předky."""
    kept: dict[int, OutlineEntry] = {}
    ancestors: list[tuple[int, OutlineEntry]] = []
    for position, entry in enumerate(entries):
        ancestors = [
            (index, ancestor) for index, ancestor in ancestors if ancestor.depth < entry.depth
        ]
        if contains_words(entry.division.title, heading):
            kept.update(ancestors)
            kept[position] = entry
        ancestors.append((position, entry))
    return [kept[position] for position in sorted(kept)]
