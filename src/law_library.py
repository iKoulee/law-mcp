"""Čtecí strana databáze: co server o zákonech ví a jak to najde.

Spojuje metadata (akty, znění, členění, aliasy), tabulku chunků a způsob
hledání. Vrací doménové objekty; jak se ukážou čtenáři, řeší `law_presentation`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, Protocol

from act_lookup import ActFinder, UnknownActError
from czech_text import contains_words
from law_model import (
    Act,
    ActVersion,
    Amendment,
    ApplicationDay,
    Correction,
    OutlineEntry,
    Reference,
    UnitChange,
    VersionReference,
    effective_version,
)
from law_search import Hit, SearchMethod, SearchScope
from metadata_migrations import REFERENCE_REVISION, UNIT_HISTORY_REVISION
from unit_label import UnitSelector, enclosing_point, parse_unit_label
from version_changes import UnitChanges, compare_units

type ChunkRow = dict[str, Any]


class LibraryCatalog(Protocol):
    """Co čtecí strana potřebuje z metadat."""

    def acts(self) -> list[Act]: ...

    def catalog_acts(self) -> list[Act]: ...

    def aliases(self) -> dict[str, list[str]]: ...

    def amendments_of(self, act_id: str) -> list[Amendment]: ...

    def repeal_days(self) -> dict[str, str]: ...

    def amendments_by(self, act_id: str) -> list[Amendment]: ...

    def unit_changes(self, act_id: str, unit: str, number: str) -> list[UnitChange]: ...

    def unit_changes_between(self, act_id: str, after: str, until: str) -> list[UnitChange]: ...

    def require_revision(self, required: int) -> None: ...

    def references_from(self, version_id: str, unit: str, number: str) -> list[Reference]: ...

    def references_to(
        self, act_id: str, unit: str | None, number: str | None
    ) -> list[VersionReference]: ...

    def versions(self, act_id: str) -> list[ActVersion]: ...

    def outline(self, version_id: str) -> list[OutlineEntry]: ...

    def versions_starting_between(self, after: str, until: str) -> list[ActVersion]: ...

    def versions_effective_on(self, day: str) -> list[ActVersion]: ...

    def version_count(self) -> int: ...

    def data_dates(self) -> dict[str, str]: ...

    def corrections(self, act_id: str) -> list[Correction]: ...

    def application_days(self, act_id: str) -> list[ApplicationDay]: ...


class LibraryChunks(Protocol):
    """Co čtecí strana potřebuje z tabulky chunků mimo hledání."""

    def unit_rows(self, version_id: str, unit: str, number: str) -> list[ChunkRow]: ...

    def version_parts(self, version_id: str) -> list[ChunkRow]: ...


class NoEffectiveVersionError(LookupError):
    """Databáze nemá znění aktu účinné k danému dni."""

    def __init__(
        self, act: Act, day: date, versions: list[ActVersion], repealed_on: str | None = None
    ) -> None:
        super().__init__(f"Akt {act.citation} nemá v databázi znění účinné k {day.isoformat()}.")
        self.act = act
        self.day = day
        self.versions = versions  # znění, která databáze má
        self.repealed_on = repealed_on  # den zrušení aktu; None, když zrušen není


class ActOutsideDatabaseError(LookupError):
    """Akt zná katalog svého zdroje, ale databáze jeho text nemá."""

    def __init__(self, act: Act, amended: list[Act], repealed_on: str | None = None) -> None:
        super().__init__(f"Text aktu {act.citation} databáze nemá.")
        self.act = act
        self.amended = amended  # akty, které akt jako novela mění
        self.repealed_on = repealed_on  # den zrušení aktu; None, když zrušen není


@dataclass(frozen=True)
class ActOnDay:
    """Akt a jeho znění účinné ke dni; None, když databáze takové znění nemá."""

    act: Act
    version: ActVersion | None


@dataclass(frozen=True)
class FoundActs:
    """Akty, které dotaz jmenuje: ty, které databáze má, a ostatní akty katalogu."""

    in_database: list[ActOnDay]
    outside: list[Act]  # akty katalogu, jejichž text databáze nemá (novely, zrušené předpisy…)
    repealed: dict[str, str] = field(default_factory=dict)  # act_id → den zrušení nalezených aktů


@dataclass(frozen=True)
class HistoryEntry:
    """Změna jednotky a novela, která ji provedla; None, když novelu katalog nezná."""

    change: UnitChange
    amending_act: Act | None


@dataclass(frozen=True)
class Provision:
    """Jednotka znění (paragraf, článek…) se všemi svými částmi v pořadí dokumentu."""

    act: Act
    version: ActVersion
    rows: list[ChunkRow]
    last_change: HistoryEntry | None = None  # poslední změna jednotky, kterou znění obsahuje
    outgoing_references: int = 0  # odkazy jednotky ve znění
    incoming_references: int = 0  # odkazy na jednotku ze znění, která se ke dni čtou
    # dny, od kterých se akt nebo jeho části použijí, když se liší od vstupu v platnost
    application_days: list[ApplicationDay] = field(default_factory=list)
    # opravy textu, které znění nenese: vyhlášený text je nikdy nezapracuje
    missing_corrections: list[Correction] = field(default_factory=list)


@dataclass(frozen=True)
class ProvisionHistory:
    """Změny jednotky aktu od nejnovější."""

    act: Act
    changes: list[HistoryEntry]


class ReferenceDirection(StrEnum):
    """Odkazy z jednotky, nebo odkazy na ni."""

    OUTGOING = "outgoing"
    INCOMING = "incoming"


@dataclass(frozen=True)
class LinkedReference:
    """Odkaz a akt na jeho druhém konci: u odkazů z jednotky cíl, u odkazů na ni zdroj.

    None, když akt nezná databáze ani katalog (např. předpis EU, který e-Sbírka
    jmenuje vlastním identifikátorem).
    """

    reference: Reference
    other_act: Act | None


@dataclass(frozen=True)
class ProvisionReferences:
    """Odkazy jednotky aktu jedním směrem."""

    act: Act
    unit: UnitSelector | None  # None: akt jako celek
    direction: ReferenceDirection
    references: list[LinkedReference]
    version: ActVersion | None = None  # znění, jehož odkazy z jednotky to jsou


@dataclass(frozen=True)
class Structure:
    """Členění znění aktu: části, hlavy, díly… s rozsahem jednotek."""

    act: Act
    version: ActVersion
    entries: list[OutlineEntry]
    application_days: list[ApplicationDay] = field(default_factory=list)


@dataclass(frozen=True)
class SearchResult:
    """Nalezené chunky; `act` je akt, na který se hledání omezilo."""

    act: Act | None
    hits: list[Hit]
    source_systems: list[str] = field(default_factory=list)  # zdroje nalezených aktů, každý jednou


@dataclass(frozen=True)
class ActChanges:
    """Co se v aktu změnilo mezi dvěma dny."""

    act: Act
    old: ActVersion | None  # znění účinné k počátečnímu dni
    new: ActVersion | None  # znění účinné ke konečnému dni
    versions: list[ActVersion]  # znění, jejichž účinnost začala mezi oběma dny
    units: UnitChanges | None  # None, když databáze nemá obě znění
    amendments: dict[str, list[Act]]  # version_id → novely, které tím dnem nabyly účinnosti
    # označení jednotky → novely, které ji mezi dny změnily
    unit_amendments: dict[str, list[Act]] = field(default_factory=dict)
    # opravy textu vyhlášené mezi dny; platí zpětně od vyhlášení aktu
    corrections: list[Correction] = field(default_factory=list)


@dataclass(frozen=True)
class Overview:
    """Kolik toho databáze má a k jakému dni jsou data každého zdroje jistě aktuální."""

    acts: int
    versions: int
    data_dates: dict[str, str]  # source_system → den


class LawLibrary:
    """Dotazy serveru nad metadaty, tabulkou chunků a zvoleným způsobem hledání."""

    def __init__(
        self, catalog: LibraryCatalog, chunks: LibraryChunks, search: SearchMethod
    ) -> None:
        self._catalog = catalog
        self._chunks = chunks
        self._search = search

    def find_acts(self, query: str, day: date) -> FoundActs:
        """Akty, které dotaz jmenuje: akty databáze se zněním účinným ke dni, pak ostatní."""
        database_acts = {act.act_id: act for act in self._catalog.acts()}
        found_in_database = ActFinder(list(database_acts.values()), self._catalog.aliases()).find(
            query
        )
        outside: list[Act] = []
        # Katalog najde i akt databáze, jehož název databáze nemá (znění ze SPARQL).
        for act in self._catalog_finder().find(query):
            if act.act_id in database_acts:
                found_in_database.append(database_acts[act.act_id])
            else:
                outside.append(act)
        in_database = [
            ActOnDay(act, effective_version(self._catalog.versions(act.act_id), day))
            for act in dict.fromkeys(found_in_database)
        ]
        found_ids = {act.act_id for act in [*found_in_database, *outside]}
        repealed = {
            act_id: day
            for act_id, day in self._catalog.repeal_days().items()
            if act_id in found_ids
        }
        return FoundActs(in_database=in_database, outside=outside, repealed=repealed)

    def provision(self, act_reference: str, unit_label: str, day: date) -> Provision:
        """Jednotka aktu ve znění účinném ke dni; prázdné řádky, když ji znění nemá."""
        act, version = self._effective(act_reference, day)
        selector, rows = self._unit_rows(version, parse_unit_label(unit_label))
        if not rows:
            return Provision(act=act, version=version, rows=rows)
        outgoing = self._catalog.references_from(version.version_id, selector.unit, selector.number)
        incoming = self._catalog.references_to(act.act_id, selector.unit, selector.number)
        return Provision(
            act=act,
            version=version,
            rows=rows,
            last_change=self._last_change(act, selector, version),
            outgoing_references=len(outgoing),
            incoming_references=len(self._from_versions_read_on(incoming, day)),
            application_days=self._catalog.application_days(act.act_id),
            missing_corrections=self._missing_corrections(act, version),
        )

    def _unit_rows(
        self, version: ActVersion, selector: UnitSelector
    ) -> tuple[UnitSelector, list[ChunkRow]]:
        """Řádky jednotky; vnořený bod (1.1.3.6) je textem bodu, ve kterém leží (1.1.3)."""
        rows = self._chunks.unit_rows(version.version_id, selector.unit, selector.number)
        enclosing = enclosing_point(selector)
        if rows or enclosing is None:
            return selector, rows
        return self._unit_rows(version, enclosing)

    def provision_history(self, act_reference: str, unit_label: str) -> ProvisionHistory:
        """Změny jednotky aktu od nejnovější, i ty, které ještě nenabyly účinnosti."""
        selector = parse_unit_label(unit_label)
        self._catalog.require_revision(UNIT_HISTORY_REVISION)
        act = self._resolve(act_reference)
        changes = self._catalog.unit_changes(act.act_id, selector.unit, selector.number)
        return ProvisionHistory(act=act, changes=self._with_amending_acts(changes))

    def references(
        self, act_reference: str, unit_label: str, day: date, direction: ReferenceDirection
    ) -> ProvisionReferences:
        """Odkazy z jednotky ve znění účinném ke dni, nebo na ni ze znění účinných ke dni.

        Bez označení jednotky jde o odkazy na akt jako celek (např. na prováděcí předpis).
        """
        self._catalog.require_revision(REFERENCE_REVISION)
        if direction is ReferenceDirection.INCOMING:
            return self._references_to(act_reference, unit_label, day)
        selector = parse_unit_label(unit_label)
        act, version = self._effective(act_reference, day)
        references = self._catalog.references_from(
            version.version_id, selector.unit, selector.number
        )
        known = self._known_acts()
        return ProvisionReferences(
            act=act,
            unit=selector,
            direction=direction,
            references=[
                LinkedReference(reference, known.get(reference.target_act_id))
                for reference in references
            ],
            version=version,
        )

    def structure(self, act_reference: str, day: date, heading: str = "") -> Structure:
        """Členění znění účinného ke dni; s nadpisem jen prvky, které ho obsahují, a jejich předci."""
        act, version = self._effective(act_reference, day)
        entries = self._catalog.outline(version.version_id)
        if heading.strip():
            entries = _matching_with_ancestors(entries, heading)
        return Structure(
            act=act,
            version=version,
            entries=entries,
            application_days=self._catalog.application_days(act.act_id),
        )

    def search(
        self, query: str, day: date, limit: int, act_reference: str | None = None
    ) -> SearchResult:
        """Nejlepší chunky ve zněních účinných ke dni, případně jen v jednom aktu."""
        act = self._resolve(act_reference) if act_reference else None
        act_id = act.act_id if act else None
        scope = SearchScope(day=day, act_id=act_id, superseded=self._superseded(day, act_id))
        hits = self._search.search(query, scope, limit)
        return SearchResult(act=act, hits=hits, source_systems=self._source_systems(hits))

    def act_changes(self, act_reference: str, since: date, until: date) -> ActChanges:
        """Znění aktu, která začala platit mezi dny, a jednotky, které se mezi nimi liší."""
        act = self._resolve(act_reference)
        versions = self._catalog.versions(act.act_id)
        old = effective_version(versions, since)
        new = effective_version(versions, until)
        started = [version for version in versions if _starts_between(version, since, until)]
        old_parts, new_parts = self._parts(old), self._parts(new)
        units = compare_units(old_parts, new_parts) if old is not None and new is not None else None
        return ActChanges(
            act=act,
            old=old,
            new=new,
            versions=started,
            units=units,
            amendments=self._amendments_with(act, started),
            unit_amendments=self._unit_amendments(act, (since, until), [*old_parts, *new_parts]),
            corrections=[
                correction
                for correction in self._catalog.corrections(act.act_id)
                if since.isoformat() < correction.published_on <= until.isoformat()
            ],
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
            data_dates=self.data_dates(),
        )

    def data_dates(self) -> dict[str, str]:
        """Den, ke kterému jsou data zdroje jistě aktuální, po zdrojích."""
        return self._catalog.data_dates()

    def _source_systems(self, hits: Sequence[Hit]) -> list[str]:
        sources = {act.act_id: act.source_system for act in self._catalog.acts()}
        hit_acts = dict.fromkeys(hit.row["act_id"] for hit in hits)
        return list(dict.fromkeys(sources[act_id] for act_id in hit_acts if act_id in sources))

    def _missing_corrections(self, act: Act, version: ActVersion) -> list[Correction]:
        """Opravy, které znění nenese: konsolidované znění je zapracovává, vyhlášený text ne."""
        if not version.is_promulgated:
            return []
        return self._catalog.corrections(act.act_id)

    def _parts(self, version: ActVersion | None) -> list[ChunkRow]:
        return [] if version is None else self._chunks.version_parts(version.version_id)

    def _last_change(
        self, act: Act, selector: UnitSelector, version: ActVersion
    ) -> HistoryEntry | None:
        """Nejnovější změna jednotky, která nabyla účinnosti nejpozději se zněním."""
        changes = self._catalog.unit_changes(act.act_id, selector.unit, selector.number)
        contained = [change for change in changes if change.effective_from <= version.valid_from]
        return self._with_amending_acts(contained[:1])[0] if contained else None

    def _with_amending_acts(self, changes: list[UnitChange]) -> list[HistoryEntry]:
        known = self._known_acts()
        return [HistoryEntry(change, known.get(change.amending_act_id)) for change in changes]

    def _unit_amendments(
        self, act: Act, days: tuple[date, date], parts: list[ChunkRow]
    ) -> dict[str, list[Act]]:
        """Novely, které mezi dny změnily jednotky obou znění, podle označení jednotek."""
        since, until = days
        changes = self._catalog.unit_changes_between(
            act.act_id, since.isoformat(), until.isoformat()
        )
        if not changes:
            return {}
        amending: dict[tuple[str, str], list[str]] = {}
        for change in changes:
            amending.setdefault((change.unit, change.number), []).append(change.amending_act_id)
        labels = {part["label"]: (part["unit"], part["number"]) for part in parts}
        catalog_acts = self._catalog.catalog_acts()
        return {
            label: self._acts_with_ids(amending[unit], catalog_acts)
            for label, unit in labels.items()
            if unit in amending
        }

    def _effective(self, act_reference: str, day: date) -> tuple[Act, ActVersion]:
        act = self._resolve(act_reference)
        versions = self._catalog.versions(act.act_id)
        version = effective_version(versions, day)
        if version is None:
            raise NoEffectiveVersionError(
                act, day, versions, self._catalog.repeal_days().get(act.act_id)
            )
        return act, version

    def _resolve(self, act_reference: str) -> Act:
        """Akt databáze, který odkaz jmenuje; akt jen z katalogu se ohlásí výjimkou."""
        try:
            return self._finder().resolve(act_reference)
        except UnknownActError:
            self._refuse_act_outside_database(act_reference)
            raise

    def _refuse_act_outside_database(self, act_reference: str) -> None:
        catalog_acts = self._catalog.catalog_acts()
        named = ActFinder(catalog_acts, self._catalog.aliases()).named(act_reference)
        if len(named) != 1:
            return
        act = named[0]
        amended_ids = [
            amendment.amended_act_id for amendment in self._catalog.amendments_by(act.act_id)
        ]
        raise ActOutsideDatabaseError(
            act,
            self._acts_with_ids(amended_ids, catalog_acts),
            self._catalog.repeal_days().get(act.act_id),
        )

    def _amendments_with(self, act: Act, versions: list[ActVersion]) -> dict[str, list[Act]]:
        """Novely, které nabyly účinnosti dnem, kdy začalo platit které znění."""
        amending_by_day: dict[str, list[str]] = {}
        for amendment in self._catalog.amendments_of(act.act_id):
            amending_by_day.setdefault(amendment.effective_from, []).append(
                amendment.amending_act_id
            )
        if not amending_by_day:
            return {}
        catalog_acts = self._catalog.catalog_acts()
        return {
            version.version_id: self._acts_with_ids(
                amending_by_day[version.valid_from], catalog_acts
            )
            for version in versions
            if version.valid_from in amending_by_day
        }

    def _acts_with_ids(self, act_ids: list[str], catalog_acts: list[Act]) -> list[Act]:
        """Akty s danými identifikátory v jejich pořadí, každý jednou.

        Názvy katalogu mají přednost, protože databáze z SPARQL je má prázdné. Katalog
        i vazby novel pocházejí z týchž dumpů; akt bez záznamu by neměl co ukázat.
        """
        known = {act.act_id: act for act in [*self._catalog.acts(), *catalog_acts]}
        return [known[act_id] for act_id in dict.fromkeys(act_ids) if act_id in known]

    def _superseded(self, day: date, act_id: str | None) -> frozenset[str]:
        """Znění účinná ke dni, před kterými má přednost jiné znění téhož aktu."""
        candidates = (
            self._catalog.versions(act_id)
            if act_id
            else self._catalog.versions_effective_on(day.isoformat())
        )
        return _superseded_on(candidates, day)

    def _references_to(self, act_reference: str, unit_label: str, day: date) -> ProvisionReferences:
        selector = parse_unit_label(unit_label) if unit_label.strip() else None
        try:
            act = self._resolve(act_reference)
        except ActOutsideDatabaseError as error:
            # Odkazovat jde i na akt, jehož text databáze nemá; jmenuje ho katalog.
            act = error.act
        found = self._catalog.references_to(
            act.act_id,
            selector.unit if selector else None,
            selector.number if selector else None,
        )
        return ProvisionReferences(
            act=act,
            unit=selector,
            direction=ReferenceDirection.INCOMING,
            references=self._from_versions_read_on(found, day),
        )

    def _from_versions_read_on(
        self, found: list[VersionReference], day: date
    ) -> list[LinkedReference]:
        """Odkazy ze znění, která se ke dni čtou (bez vyhlášených textů vedle nich)."""
        if not found:
            return []
        effective = self._catalog.versions_effective_on(day.isoformat())
        superseded = _superseded_on(effective, day)
        source_acts = {
            version.version_id: version.act_id
            for version in effective
            if version.version_id not in superseded
        }
        known = self._known_acts()
        return [
            LinkedReference(item.reference, known.get(source_acts[item.version_id]))
            for item in found
            if item.version_id in source_acts
        ]

    def _known_acts(self) -> dict[str, Act]:
        """Akty databáze i katalogu podle identifikátoru; název katalogu má přednost."""
        return {act.act_id: act for act in [*self._catalog.acts(), *self._catalog.catalog_acts()]}

    def _finder(self) -> ActFinder:
        return ActFinder(self._catalog.acts(), self._catalog.aliases())

    def _catalog_finder(self) -> ActFinder:
        return ActFinder(self._catalog.catalog_acts(), self._catalog.aliases())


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
