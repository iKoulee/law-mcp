"""
Rozsah prvotního naplnění: která znění se vektorizují.

Vektorizuje se znění účinné k danému dni a už vyhlášená budoucí znění.
Rozsah se vybírá ze záznamů znění v dumpu 001, texty se nestahují.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

from esbirka_catalog import pick_version
from esbirka_dump import iter_dump_items, open_dump
from esbirka_model import Version
from esbirka_version_dump import UnitCount, VersionRecord, version_record_from_item

PUBLISHED = "PUBLIKOV"  # stav vyhlášení platně vyhlášeného znění (číselník 021)
# Sbírka zákonů a Sbírka mezinárodních smluv; Úřední list (ul0, ul1) se nevektorizuje.
COLLECTIONS = frozenset({"sb", "sm"})
# Čistá novela jen mění jiné akty, její obsah je v jejich konsolidovaných zněních.
# Smíšená novela má i vlastní ustanovení, a proto v rozsahu zůstává.
PURE_AMENDMENT = "CISTNOV"
# Podtypy aktů typu „právní předpis“ (PRAVPRED) a „mezinárodní akt“ (MEZINAKT) z číselníku 017.
# Ostatní akty (sdělení, oznámení, nálezy, úplná znění…) normativní text nenesou,
# nebo ho jen opakují: úplné znění je kopie konsolidovaného znění jiného aktu.
LEGAL_REGULATION_SUBTYPES = frozenset(
    {"ZAKONUST", "ZAKON", "OPATRSEN", "NARIZENI", "VYHLASKA", "DEKRETUST", "DEKRET"}
)
INTERNATIONAL_ACT_SUBTYPES = frozenset({"MSSMLOUVA", "MSOZNAMENI", "MSOPRAVA"})
SUBTYPES = LEGAL_REGULATION_SUBTYPES | INTERNATIONAL_ACT_SUBTYPES


type ScopeGroup = tuple[str, str]  # (sbírka, podtyp aktu)


@dataclass(frozen=True)
class ScopeSummary:
    """Kolik aktů, znění a jednotek je v rozsahu."""

    acts: int = 0
    current_versions: int = 0
    current_units: UnitCount = field(default_factory=UnitCount)
    future_versions: int = 0
    future_units: UnitCount = field(default_factory=UnitCount)

    def __add__(self, other: ScopeSummary) -> ScopeSummary:
        """Součet souhrnů skupin, které nemají společné akty."""
        return ScopeSummary(
            acts=self.acts + other.acts,
            current_versions=self.current_versions + other.current_versions,
            current_units=self.current_units + other.current_units,
            future_versions=self.future_versions + other.future_versions,
            future_units=self.future_units + other.future_units,
        )


# Začátek historie znění: rozhodnuto 13. 12. 2026 (krok 10.6 fáze 10), dřívější se doplní
# novým naplněním s jiným začátkem.
DEFAULT_HISTORY_FROM = date(2020, 1, 1)


@dataclass(frozen=True)
class History:
    """Minulá znění, která se vektorizují vedle účinných a budoucích."""

    since: date  # minulá konsolidovaná znění účinná v některý den od tohoto
    repealed_acts: bool = False  # i znění aktů zrušených do dne výběru


@dataclass(frozen=True)
class VersionScope:
    """Která znění se vektorizují: účinná k danému dni a budoucí, s historií i minulá."""

    day: date
    history: History | None = None

    def select(self, records: Iterable[VersionRecord]) -> list[VersionRecord]:
        return select_versions(records, self.day, self.history)


def published_versions(records: Iterable[VersionRecord]) -> list[VersionRecord]:
    """Platně vyhlášená znění; stažená (DEPUBLIK, STORNO…) mezi nimi nejsou."""
    return [record for record in records if record.publication_state == PUBLISHED]


def select_versions(
    records: Iterable[VersionRecord], day: date, history: History | None = None
) -> list[VersionRecord]:
    """Znění aktů v rozsahu, která se mají vektorizovat, v pořadí aktů.

    Bez historie znění účinné k danému dni a budoucí konsolidovaná znění;
    s ní i minulá konsolidovaná znění, která byla účinná v některý den od jejího začátku.
    """
    published = published_versions(records)
    return [
        selected
        for versions in _group_by_act(published).values()
        if _is_act_in_scope(_latest(versions), day, history)
        for selected in _select_act_versions(versions, day, history)
    ]


def repeal_days(records: Iterable[VersionRecord]) -> dict[str, str]:
    """Den zrušení každého zrušeného aktu (klíč aktu → ISO datum), z jeho nejnovějšího znění."""
    return {
        act: latest.repealed_on
        for act, versions in _group_by_act(records).items()
        if (latest := _latest(versions)).repealed_on is not None
    }


def end_at_repeal(records: Iterable[VersionRecord]) -> list[VersionRecord]:
    """Znění zrušeného aktu bez konce účinnosti skončí den před zrušením aktu.

    Konsolidovaná znění zrušeného aktu e-Sbírka ukončuje sama, vyhlášené znění
    ne: podle její konvence platí bez omezení, i když akt už zrušen je.
    """
    listed = list(records)
    repeals = repeal_days(listed)
    return [_ended_at(record, repeals.get(record.act)) for record in listed]


def _ended_at(record: VersionRecord, repealed_on: str | None) -> VersionRecord:
    if repealed_on is None or record.version.valid_to is not None:
        return record
    # Znění, které začalo až po zrušení, by skončilo dřív, než začalo; data nesedí, zůstává.
    if record.version.valid_from >= repealed_on:
        return record
    day_before = (date.fromisoformat(repealed_on) - timedelta(days=1)).isoformat()
    return replace(record, version=replace(record.version, valid_to=day_before))


def _latest(versions: list[VersionRecord]) -> VersionRecord:
    """Nejnovější znění aktu. Údaje o aktu (zrušení, druh) se v dumpu opakují u každého
    znění zvlášť a nemusí se shodovat; platí ty z nejnovějšího."""
    return max(
        versions,
        key=lambda record: (record.version.valid_from, not record.version.is_promulgated),
    )


def _is_act_in_scope(latest: VersionRecord, day: date, history: History | None) -> bool:
    if latest.collection not in COLLECTIONS:
        return False
    if latest.subtype not in SUBTYPES:
        return False
    if latest.act_kind == PURE_AMENDMENT:
        return False
    if _is_repealed(latest, day):
        return history is not None and history.repealed_acts
    return True


def _is_repealed(record: VersionRecord, day: date) -> bool:
    """Zrušený akt. Akt se zrušením k budoucímu dni zůstává do té doby v rozsahu."""
    return record.repealed_on is not None and record.repealed_on <= day.isoformat()


def _group_by_act(records: Iterable[VersionRecord]) -> dict[str, list[VersionRecord]]:
    by_act: dict[str, list[VersionRecord]] = defaultdict(list)
    for record in records:
        by_act[record.act].append(record)
    return by_act


def _select_act_versions(
    versions: list[VersionRecord], day: date, history: History | None
) -> list[VersionRecord]:
    effective = _effective_version(versions, day)
    is_consolidated = any(not record.version.is_promulgated for record in versions)
    return [
        record
        for record in versions
        if record.version == effective
        or _is_future_consolidation(record, day)
        or _is_in_history(record, history, is_consolidated)
    ]


def _effective_version(versions: list[VersionRecord], day: date) -> Version | None:
    """Znění účinné k danému dni; None, když akt k tomu dni účinný není.

    Vyhlášené znění nemá konec účinnosti. Akt s konsolidovanými zněními,
    z nichž žádné není účinné, už (nebo ještě) účinný není, i když jeho
    vyhlášené znění formálně „platí“. Vyhlášené znění se proto bere jen
    u aktů bez konsolidace (mezinárodní smlouvy).
    """
    consolidated = [record.version for record in versions if not record.version.is_promulgated]
    candidates = consolidated or [record.version for record in versions]
    effective = [version for version in candidates if version.is_effective_on(day)]
    if not effective:
        return None
    return pick_version(effective, day)


def _is_future_consolidation(record: VersionRecord, day: date) -> bool:
    return not record.version.is_promulgated and _is_future(record, day)


def _is_in_history(record: VersionRecord, history: History | None, is_consolidated: bool) -> bool:
    """Minulé znění účinné v některý den od začátku historie: konsolidované, a jen
    u aktu bez konsolidovaných znění (smlouvy) vyhlášené."""
    if history is None or (is_consolidated and record.version.is_promulgated):
        return False
    valid_to = record.version.valid_to
    return valid_to is not None and valid_to >= history.since.isoformat()


def _is_future(record: VersionRecord, day: date) -> bool:
    return record.version.valid_from > day.isoformat()


def summarize(selected: Iterable[VersionRecord], day: date) -> dict[ScopeGroup, ScopeSummary]:
    """Souhrn vybraných znění po sbírkách a podtypech aktů."""
    groups: dict[ScopeGroup, list[VersionRecord]] = defaultdict(list)
    for record in selected:
        groups[(record.collection, record.subtype)].append(record)
    return {group: _summarize_group(records, day) for group, records in groups.items()}


def _summarize_group(records: list[VersionRecord], day: date) -> ScopeSummary:
    future = [record for record in records if _is_future(record, day)]
    current = [record for record in records if not _is_future(record, day)]
    return ScopeSummary(
        acts=len({record.act for record in records}),
        current_versions=len(current),
        current_units=_total_units(current),
        future_versions=len(future),
        future_units=_total_units(future),
    )


def _total_units(records: list[VersionRecord]) -> UnitCount:
    return sum((record.units for record in records), UnitCount())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

TABLE_HEADER = (
    f"{'Skupina':<22}{'Akty':>7}{'Znění':>8}{'§':>9}{'Čl.':>8}{'Přílohy':>9}"
    f"{'Bud. znění':>12}{'Bud. jedn.':>12}"
)
TOTAL_LABEL = "Celkem"


def format_row(label: str, summary: ScopeSummary) -> str:
    units = summary.current_units
    return (
        f"{label:<22}{summary.acts:>7}{summary.current_versions:>8}{units.paragraphs:>9}"
        f"{units.articles:>8}{units.attachments:>9}{summary.future_versions:>12}"
        f"{summary.future_units.total:>12}"
    )


def format_summaries(summaries: dict[ScopeGroup, ScopeSummary]) -> list[str]:
    """Tabulka souhrnu: skupiny od největší, na konci součet."""
    ordered = sorted(summaries.items(), key=lambda item: -item[1].current_units.total)
    total = sum(summaries.values(), ScopeSummary())
    return [
        TABLE_HEADER,
        *(format_row(" ".join(group), summary) for group, summary in ordered),
        format_row(TOTAL_LABEL, total),
    ]


def main(argv: Sequence[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="Spočítej akty, znění a jednotky v rozsahu prvotního naplnění z dumpu 001."
    )
    ap.add_argument("dump", type=Path, help="Stažený dump 001PravniAktZneni.json.gz")
    ap.add_argument(
        "--date",
        type=date.fromisoformat,
        default=date.today(),
        help="Den, ke kterému se určuje účinnost (výchozí: dnes)",
    )
    args = ap.parse_args(argv)

    with open_dump(args.dump) as stream:
        records = [version_record_from_item(item) for item in iter_dump_items(stream)]
    selected = select_versions(records, args.date)

    print(
        f"Rozsah k {args.date.isoformat()}: {len(records)} znění v dumpu, vybráno {len(selected)}"
    )
    print("\n".join(format_summaries(summarize(selected, args.date))))


if __name__ == "__main__":
    main()
