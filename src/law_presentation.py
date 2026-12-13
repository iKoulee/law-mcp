"""Jak se odpovědi `LawLibrary` ukážou čtenáři nástrojů serveru (Markdown pro LLM).

Výstup nese vždy akt (citaci), označení jednotky ze zdroje a znění, ze
kterého text pochází, aby se dal citovat a ověřit; text zdroje s upozorněním
(`SOURCE_NOTICES`) končí jím.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import esbirka_model
import eurlex_model
from act_lookup import AmbiguousActError, UnknownActError
from law_library import (
    ActChanges,
    ActOnDay,
    ActOutsideDatabaseError,
    FoundActs,
    HistoryEntry,
    NoEffectiveVersionError,
    Overview,
    Provision,
    ProvisionHistory,
    SearchResult,
    Structure,
)
from law_model import Act, ActVersion, OutlineEntry, UnitChangeKind

RESULT_SEPARATOR = "\n---\n"
FOOTNOTES_HEADING = "Poznámky pod čarou:"
# Víc položek seznamu změn by čtenáře zahltilo; zbytek se jen spočítá.
MAX_LISTED_VERSIONS = 100
# Podle slov z názvu najde katalog všech aktů stovky aktů; čtenáři stačí ty nejkratší.
MAX_LISTED_OUTSIDE_ACTS = 10
_INDENT = "  "
# Jméno zdroje ve 2. pádě („data e-Sbírky“); neznámý zdroj se jmenuje svým identifikátorem.
SOURCE_NAMES_GENITIVE = {
    esbirka_model.SOURCE_SYSTEM: "e-Sbírky",
    eurlex_model.SOURCE_SYSTEM: "EUR-Lexu",
}
# Co musí čtenář vědět o textu ze zdroje: odkud je, pod jakou licencí a co je závazné.
# Zdroj bez upozornění tu nemá záznam.
SOURCE_NOTICES = {
    eurlex_model.SOURCE_SYSTEM: (
        "Zdroj: EUR-Lex, © Evropská unie, CC BY 4.0; text převeden z formátu Formex "
        "a rozdělen na jednotky. Právně závazný je jen text zveřejněný v Úředním věstníku EU, "
        "konsolidované znění slouží pouze pro informaci."
    ),
}
_RETRY_WITH_CITATION = "Zopakuj dotaz s citací aktu."
# Co novela s jednotkou udělala, podstatným jménem (jednotka je paragraf i příloha).
CHANGE_NAMES = {
    UnitChangeKind.INSERTED: "vložení",
    UnitChangeKind.AMENDED: "změna",
    UnitChangeKind.REPEALED: "zrušení",
    UnitChangeKind.CORRECTED: "oprava",
}


def czech_date(iso: str) -> str:
    """'2026-01-01' → '1. 1. 2026'."""
    day = date.fromisoformat(iso)
    return f"{day.day}. {day.month}. {day.year}"


def describe_version(version: ActVersion) -> str:
    if version.is_promulgated:
        return "vyhlášené znění"
    return f"znění účinné {_validity(version.valid_from, version.valid_to)}"


def unit_count(count: int) -> str:
    if count == 1:
        return "1 jednotka"
    if 2 <= count <= 4:
        return f"{count} jednotky"
    return f"{count} jednotek"


def format_search(query: str, day: date, result: SearchResult) -> str:
    where = f" v {result.act.citation}" if result.act else ""
    scope = f"(účinné k {czech_date(day.isoformat())})"
    if not result.hits:
        return f"Žádné výsledky pro „{query}“{where} {scope}."
    parts = [f"# Výsledky hledání: „{query}“{where} {scope}\n"]
    for rank, hit in enumerate(result.hits, start=1):
        parts.append(_format_hit(rank, hit.row, hit.similarity))
        parts.append(RESULT_SEPARATOR)
    return _with_notices("\n".join(parts), result.source_systems)


def format_provision(provision: Provision, unit_label: str) -> str:
    act, version = provision.act, provision.version
    if not provision.rows:
        return f"{act.citation} nemá ve {_locative(version)} jednotku „{unit_label}“."
    units = _split_units(provision.rows)
    text = RESULT_SEPARATOR.join(_format_unit(act, version, rows) for rows in units)
    if provision.last_change is not None:
        text += f"\n\n{_last_change_line(provision.last_change)}"
    return _with_notices(text, [act.source_system])


def format_provision_history(history: ProvisionHistory, unit_label: str) -> str:
    act = history.act
    if not history.changes:
        return (
            f"Žádná změna jednotky „{unit_label}“ aktu {act.citation} není známa: jednotka se "
            "od vyhlášení nezměnila, nebo zdroj aktu změny jednotek nevede."
        )
    lines = [f"# Historie změn: {act.citation}, {unit_label}"]
    if act.title:
        lines.append(act.title)
    lines.append("")
    lines.extend(f"- {_history_line(entry)}" for entry in history.changes)
    return "\n".join(lines)


def format_acts(query: str, day: date, found: FoundActs) -> str:
    if not found.in_database and not found.outside:
        return (
            f"Žádný akt neodpovídá „{query}“. Zkus citaci (89/2012 Sb., (EU) 2016/679), "
            "zkratku (OZ, GDPR) nebo slova z názvu aktu."
        )
    sections = [
        [
            f"- {_act_line(act_on_day)}{_repeal_suffix(found.repealed, act_on_day.act)}"
            for act_on_day in found.in_database
        ]
    ]
    if found.outside:
        sections.append(_outside_act_lines(found.outside, found.repealed))
    heading = f"# Akty pro „{query}“ (k {czech_date(day.isoformat())})\n\n"
    return heading + "\n\n".join("\n".join(section) for section in sections if section)


def format_structure(structure: Structure) -> str:
    lines = [
        f"# Členění: {_act_name(structure.act)}",
        f"*{describe_version(structure.version)}*",
        "",
    ]
    if not structure.entries:
        lines.append("Znění nemá členění na části, hlavy ani díly (nebo jim nadpis neodpovídá).")
    lines.extend(_entry_line(entry) for entry in structure.entries)
    return _with_notices("\n".join(lines), [structure.act.source_system])


def format_act_changes(changes: ActChanges, since: date, until: date) -> str:
    act = changes.act
    lines = [
        f"# Změny {act.citation} od {czech_date(since.isoformat())} "
        f"do {czech_date(until.isoformat())}",
    ]
    if act.title:
        lines.append(act.title)
    lines.extend(["", "Znění, která mezitím nabyla účinnosti:"])
    for version in changes.versions:
        lines.extend(_version_lines(version, changes.amendments.get(version.version_id, [])))
    if not changes.versions:
        lines.append("- žádné")
    lines.append("")
    lines.extend(_unit_change_lines(changes, since, until))
    return "\n".join(lines)


def format_new_versions(found: Sequence[ActOnDay], since: date, until: date) -> str:
    lines = [
        f"# Znění, která nabyla účinnosti od {czech_date(since.isoformat())} "
        f"do {czech_date(until.isoformat())} ({len(found)})",
        "",
    ]
    for act_on_day in found[:MAX_LISTED_VERSIONS]:
        version = act_on_day.version
        started = czech_date(version.valid_from) if version else ""
        lines.append(f"- {started}: **{act_on_day.act.citation}**{_title_suffix(act_on_day.act)}")
    if len(found) > MAX_LISTED_VERSIONS:
        lines.append(f"- … a dalších {len(found) - MAX_LISTED_VERSIONS}")
    if not found:
        lines.append("Žádné znění v databázi v tomto období účinnosti nenabylo.")
    return "\n".join(lines)


def format_overview(overview: Overview, search_method: str) -> str:
    data_lines = [
        f"- data {_source_genitive(source)} k: {czech_date(day)}"
        for source, day in overview.data_dates.items()
    ]
    return "\n".join(
        [
            "# Databáze zákonů",
            "",
            f"- akty: {overview.acts}",
            f"- znění: {overview.versions}",
            *(data_lines or ["- data: žádná"]),
            f"- způsob hledání: {search_method}",
        ]
    )


def format_unknown_act(error: UnknownActError) -> str:
    if not error.suggestions:
        return f"{error} Najdi ho nástrojem find_act."
    return "\n".join(
        [
            f"{error} Podle názvu by mohlo jít o:",
            *(f"- {_act_reference(act)}" for act in error.suggestions),
            _RETRY_WITH_CITATION,
        ]
    )


def format_ambiguous_act(error: AmbiguousActError) -> str:
    return "\n".join(
        [
            f"{str(error).removesuffix('.')}:",
            *(f"- {_act_reference(act)}" for act in error.candidates),
            _RETRY_WITH_CITATION,
        ]
    )


def format_act_outside_database(error: ActOutsideDatabaseError) -> str:
    act = error.act
    repeal = f", {_repeal(error.repealed_on)}," if error.repealed_on else ""
    lines = [
        f"Text aktu {act.citation} databáze nemá: {_act_reference(act)}{repeal} je v katalogu "
        f"{_source_genitive(act.source_system)}, ale databáze vede jen platné předpisy, "
        "ne novely, zrušené a jiné akty."
    ]
    if error.amended:
        lines.append("Akt mění tyto akty; ptej se na jejich znění:")
        lines.extend(f"- {_act_reference(act)}" for act in error.amended)
    return "\n".join(lines)


def format_missing_version(error: NoEffectiveVersionError) -> str:
    repeal = f"; akt je {_repeal(error.repealed_on)}" if error.repealed_on else ""
    lines = [
        f"{error.act.citation} nemá v databázi znění účinné k "
        f"{czech_date(error.day.isoformat())}{repeal}. Databáze má:"
    ]
    lines.extend(f"- {describe_version(version)}" for version in error.versions)
    return "\n".join(lines)


def _format_hit(rank: int, row: dict[str, Any], similarity: float | None) -> str:
    lines = [f"### [{rank}] {row['act_citation']}, {_unit_heading(row)}"]
    lines.extend(_context_lines(row))
    lines.extend(["", row["text"], ""])
    meta = [f"účinné {_validity(row['valid_from'], row['valid_to'])}"]
    if row["part_count"] > 1:
        meta.append(
            f"část {row['part']} ze {row['part_count']} (celé ustanovení vrátí get_provision)"
        )
    if similarity is not None:
        meta.append(f"relevance: {similarity:.2%}")
    lines.append(f"*{' | '.join(meta)}*")
    return "\n".join(lines)


def _format_unit(act: Act, version: ActVersion, rows: list[dict[str, Any]]) -> str:
    first = rows[0]
    lines = [f"# {act.citation}, {_unit_heading(first)}"]
    if act.title:
        lines.append(act.title)
    lines.extend(_context_lines(first))
    lines.extend(["", *(row["text"] for row in rows)])
    footnotes = list(dict.fromkeys(note for row in rows for note in row["footnotes"]))
    if footnotes:
        lines.extend(["", FOOTNOTES_HEADING, *footnotes])
    meta = [describe_version(version)]
    if first["eli"]:
        meta.append(f"ELI: {first['eli']}")
    lines.extend(["", f"*{' | '.join(meta)}*"])
    return "\n".join(lines)


def _source_genitive(source_system: str) -> str:
    return SOURCE_NAMES_GENITIVE.get(source_system, source_system)


def _with_notices(text: str, source_systems: Sequence[str]) -> str:
    """Text s upozorněními zdrojů na konci, každým jednou."""
    notices = [
        SOURCE_NOTICES[source]
        for source in dict.fromkeys(source_systems)
        if source in SOURCE_NOTICES
    ]
    if not notices:
        return text
    return "\n\n".join([text.rstrip("\n"), *notices])


def _split_units(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Řádky po jednotkách: víc jednotek stejného označení (články příloh) zvlášť."""
    units: list[list[dict[str, Any]]] = []
    for row in rows:
        if row["part"] == 1 or not units:
            units.append([])
        units[-1].append(row)
    return units


def _unit_heading(row: dict[str, Any]) -> str:
    heading = f" – {row['heading']}" if row["heading"] else ""
    return f"{row['label']}{heading}"


def _context_lines(row: dict[str, Any]) -> list[str]:
    lines = []
    if row["breadcrumb"]:
        lines.append(f"*{row['breadcrumb']}*")
    if row["group_heading"]:
        lines.append(f"**{row['group_heading']}**")
    return lines


def _act_reference(act: Act) -> str:
    return f"**{act.citation}**{_title_suffix(act)} ({act.act_id})"


def _last_change_line(entry: HistoryEntry) -> str:
    change = entry.change
    return (
        f"Poslední změna jednotky: {CHANGE_NAMES[change.kind]} s účinností od "
        f"{czech_date(change.effective_from)}, {_amending_citation(entry)}; "
        "všechny změny vrátí provision_history."
    )


def _history_line(entry: HistoryEntry) -> str:
    change = entry.change
    amending = (
        _act_reference(entry.amending_act)
        if entry.amending_act is not None
        else change.amending_act_id
    )
    return f"{czech_date(change.effective_from)} – {CHANGE_NAMES[change.kind]}: {amending}"


def _amending_citation(entry: HistoryEntry) -> str:
    if entry.amending_act is None:
        return entry.change.amending_act_id
    return entry.amending_act.citation


def _act_line(found: ActOnDay) -> str:
    line = _act_reference(found.act)
    if found.version is None:
        return f"{line}; k tomuto dni nemá v databázi účinné znění"
    return f"{line}; {describe_version(found.version)}"


def _outside_act_lines(acts: Sequence[Act], repealed: Mapping[str, str]) -> list[str]:
    lines = ["Další akty, jejichž text databáze nemá (novely, zrušené a jiné akty):"]
    lines.extend(
        f"- {_act_reference(act)}{_repeal_suffix(repealed, act)}"
        for act in acts[:MAX_LISTED_OUTSIDE_ACTS]
    )
    if len(acts) > MAX_LISTED_OUTSIDE_ACTS:
        lines.append(f"- … a dalších {len(acts) - MAX_LISTED_OUTSIDE_ACTS}")
    return lines


def _repeal_suffix(repealed: Mapping[str, str], act: Act) -> str:
    if act.act_id not in repealed:
        return ""
    return f"; {_repeal(repealed[act.act_id])}"


def _repeal(repealed_on: str) -> str:
    return f"zrušen s účinností od {czech_date(repealed_on)}"


def _act_name(act: Act) -> str:
    return f"{act.citation}{_title_suffix(act)}"


def _title_suffix(act: Act) -> str:
    return f" – {act.title}" if act.title else ""


def _entry_line(entry: OutlineEntry) -> str:
    indent = _INDENT * (entry.depth - 1)
    units = entry.first_unit
    if entry.last_unit != entry.first_unit:
        units = f"{entry.first_unit} – {entry.last_unit}"
    return f"{indent}- {entry.division.title} ({units}, {unit_count(entry.unit_count)})"


def _version_lines(version: ActVersion, amendments: Sequence[Act]) -> list[str]:
    if not amendments:
        return [f"- {describe_version(version)}"]
    return [
        f"- {describe_version(version)}, novely:",
        *(f"{_INDENT}- {_act_reference(act)}" for act in amendments),
    ]


def _unit_change_lines(changes: ActChanges, since: date, until: date) -> list[str]:
    if changes.units is None:
        missing = since if changes.old is None else until
        return [
            "Jednotky nejde srovnat: databáze nemá znění účinné "
            f"k {czech_date(missing.isoformat())}."
        ]
    units = changes.units
    amendments = changes.unit_amendments
    return [
        f"Srovnání znění účinného k {czech_date(since.isoformat())} "
        f"a k {czech_date(until.isoformat())}:",
        _labels_line("změněné", units.changed, amendments),
        _labels_line("nové", units.added, amendments),
        _labels_line("zrušené", units.removed, amendments),
    ]


def _labels_line(name: str, labels: list[str], amendments: Mapping[str, Sequence[Act]]) -> str:
    if not labels:
        return f"- {name} (0)"
    return f"- {name} ({len(labels)}): {', '.join(_amended_label(label, amendments) for label in labels)}"


def _amended_label(label: str, amendments: Mapping[str, Sequence[Act]]) -> str:
    """Označení jednotky s citacemi novel, které ji změnily."""
    if not amendments.get(label):
        return label
    return f"{label} ({', '.join(act.citation for act in amendments[label])})"


def _validity(valid_from: str, valid_to: str | None) -> str:
    validity = f"od {czech_date(valid_from)}"
    if valid_to is not None:
        validity += f" do {czech_date(valid_to)}"
    return validity


def _locative(version: ActVersion) -> str:
    """'znění účinné od …' → 'znění účinném od …' (ve znění …)."""
    if version.is_promulgated:
        return "vyhlášeném znění"
    return f"znění účinném {_validity(version.valid_from, version.valid_to)}"
