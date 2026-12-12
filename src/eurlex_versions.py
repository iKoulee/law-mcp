"""Znění aktů EU z údajů Cellaru: platnost, rozsah ke dni, katalog znění a novely.

Cellar vede u konsolidovaného znění jen den, od kterého platí; konec platnosti
se proto odvozuje: znění platí do dne před začátkem dalšího.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from act_catalog import ActCatalog
from eurlex_model import (
    SOURCE_SYSTEM,
    CellarAct,
    ConsolidatedResource,
    ConsolidatedVersion,
    act_id,
    celex_resource,
    consolidated_version_id,
    is_work_eli,
    official_journal_version_id,
)
from law_model import Act, ActVersion, Amendment, effective_version
from version_catalog import Validity, VersionCatalog


@dataclass(frozen=True)
class FoundAmendments:
    """Novely aktu podle jeho konsolidovaných znění a čísla CELEX novel, v pořadí účinnosti."""

    amendments: list[Amendment]
    amending_celexes: list[str]
    skipped: list[str]  # CELEX oprav a předchozích znění, které novelou nejsou


def act_versions(
    act: CellarAct, consolidated: Sequence[ConsolidatedVersion], retrieved_on: str
) -> list[ActVersion]:
    """Znění aktu s platností: text z Úředního věstníku a konsolidovaná znění od nejstaršího.

    Text z Úředního věstníku platí od vstupu aktu v platnost do konce jeho platnosti.
    """
    act_key = act_id(act.eli)
    official_journal = ActVersion(
        version_id=official_journal_version_id(act_key),
        act_id=act_key,
        valid_from=act.entered_into_force,
        valid_to=act.end_of_validity,
        is_promulgated=True,
        source_iri=act.eli,
        retrieved_on=retrieved_on,
    )
    return [official_journal, *_consolidated(act, consolidated, retrieved_on)]


def _consolidated(
    act: CellarAct, consolidated: Sequence[ConsolidatedVersion], retrieved_on: str
) -> list[ActVersion]:
    if not consolidated:
        return []
    act_key = act_id(act.eli)
    ends: list[str | None] = [_day_before(following.valid_from) for following in consolidated[1:]]
    ends.append(act.end_of_validity)
    return [
        ActVersion(
            version_id=consolidated_version_id(act_key, version.valid_from),
            act_id=act_key,
            valid_from=version.valid_from,
            valid_to=valid_to,
            is_promulgated=False,
            source_iri=celex_resource(version.celex),
            retrieved_on=retrieved_on,
        )
        for version, valid_to in zip(consolidated, ends, strict=True)
    ]


def _day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def versions_in_scope(versions: Sequence[ActVersion], day: date) -> list[ActVersion]:
    """Znění aktu, která se indexují: znění účinné ke dni a všechna pozdější konsolidovaná.

    Text z Úředního věstníku jen tehdy, když ke dni není účinné žádné konsolidované
    znění (akt bez nich, nebo dřív, než první začne): vedle nich formálně platí také,
    ale přednost mají ona (`effective_version`).
    """
    consolidated = [version for version in versions if not version.is_promulgated]
    effective = effective_version(versions, day)
    return [
        version
        for version in versions
        if version == effective
        or (version in consolidated and version.valid_from > day.isoformat())
    ]


def version_catalog(versions: Iterable[ActVersion]) -> VersionCatalog:
    """Katalog všech znění aktů EU, i těch mimo rozsah, s jejich platností."""
    return VersionCatalog(
        source_system=SOURCE_SYSTEM,
        versions={
            version.version_id: Validity(version.valid_from, version.valid_to)
            for version in versions
        },
    )


def amendments_of(act: CellarAct, consolidated: Sequence[ConsolidatedVersion]) -> FoundAmendments:
    """Novely aktu: akty, které konsolidovaná znění zapracovávají.

    Seznam u znění není kumulativní (vede i předchozí znění), proto novela platí
    ode dne prvního znění, které ji vede. Za novelu se počítá jen jiný akt s ELI díla;
    opravy a předchozí znění se vynechají a spočítají.
    """
    amended = act_id(act.eli)
    found = FoundAmendments(amendments=[], amending_celexes=[], skipped=[])
    for version in consolidated:
        for resource in version.consolidates:
            amending = _work_act(resource)
            if amending is None:
                _add_once(found.skipped, resource.celex)
                continue
            if amending != amended and resource.celex not in found.amending_celexes:
                found.amendments.append(Amendment(amending, amended, version.valid_from))
                found.amending_celexes.append(resource.celex)
    return found


def consolidates_amendment(act: CellarAct, version: ConsolidatedVersion) -> bool:
    """Zapracovává znění novelu, tedy jiný akt? Jinak nese jen akt sám a jeho opravy."""
    amended = act_id(act.eli)
    return any(_work_act(resource) not in (None, amended) for resource in version.consolidates)


def _work_act(resource: ConsolidatedResource) -> str | None:
    """Akt, jehož dílo zdroj je; None u opravy a předchozího znění (nemají ELI díla)."""
    if resource.eli is None or not is_work_eli(resource.eli):
        return None
    return act_id(resource.eli)


def act_catalog(acts: Iterable[Act], amendments: Iterable[Amendment]) -> ActCatalog:
    """Katalog aktů EU: akty seznamu a jejich novely, každý akt jednou, s novelami."""
    unique = {act.act_id: act for act in acts}
    return ActCatalog(
        source_system=SOURCE_SYSTEM, acts=list(unique.values()), amendments=list(amendments)
    )


def _add_once(listed: list[str], item: str) -> None:
    if item not in listed:
        listed.append(item)
