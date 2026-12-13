"""Katalog všech aktů z dumpů e-Sbírky: akty z 002, novely a změny jednotek
z konsolidačních vazeb 007 a zrušení aktů ze znění v 001.

Konsolidační vazba spojuje fragment novely s fragmentem znění, které novela
změnila: s novým fragmentem (cíl), a když ho novela zrušila, se starým (zdroj).
Den účinnosti vazby je začátek účinnosti nového znění. Cesta fragmentu
(`…/dokument/norma/cast_1/par_115/odst_2`) říká, ve které jednotce leží.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from act_catalog import ActCatalog
from esbirka_dump import DumpItem, iter_dump_items, open_dump
from esbirka_model import ELI_BASE, SOURCE_SYSTEM, act_iri, describe_act, eli_id
from esbirka_scope import published_versions, repeal_days
from esbirka_version_dump import VERSIONS_DUMP, expand_iri, version_record_from_item
from law_model import Act, Amendment, Repeal, UnitChange, UnitChangeKind, UnitKind

ACTS_DUMP = "002PravniAkt.json.gz"
AMENDMENT_LINKS_DUMP = "007PravniAktKonsolidacniVazba.json.gz"

# Identifikátor aktu jsou první čtyři segmenty cesty: „cz/sb/2012/89“.
_ACT_ID_SEGMENTS = 4
_DOCUMENT_MARKER = "/dokument/"
# Jednotku určí první segment paragrafu nebo článku, jinak první segment přílohy:
# článek v příloze je článek, paragraf v článku čisté novely je článek.
_ARTICLE_MARKERS = (("par_", UnitKind.PARAGRAPH), ("cl_", UnitKind.ARTICLE))
_ATTACHMENT_MARKER = "priloha_"
_INSERTS = "VKLADA"
_REPEALS_PART = "ZRUSCAST"
_CORRECTS = "OPRAVRED"


def act_from_item(item: DumpItem) -> Act:
    """Záznam dumpu 002 → akt s citací a vyhlášeným názvem."""
    act_key = expand_iri(item["iri"]).removeprefix(ELI_BASE).split("/", 1)[1]
    return describe_act(act_key, item["akt-citace"], item["akt-název-vyhlášený"])


def amendments_from_items(items: Iterable[DumpItem]) -> list[Amendment]:
    """Novely z konsolidačních vazeb, každá dvojice aktů a den jednou, seřazené.

    Vazba bez fragmentu měněného aktu nic neříká a vazba aktu na sebe samého
    (oprava vlastního textu) novelou není.
    """
    amendments = {amendment for item in items if (amendment := _amendment(item)) is not None}
    return sorted(
        amendments,
        key=lambda found: (found.amended_act_id, found.effective_from, found.amending_act_id),
    )


def unit_changes_from_items(items: Iterable[DumpItem]) -> list[UnitChange]:
    """Změny jednotek z konsolidačních vazeb: jedna za jednotku, den a novelu, seřazené.

    Vazba mimo jednotku (poznámka pod čarou, úvodní věta) a vazba aktu na sebe
    samého se vynechají.
    """
    instructions: dict[_ChangeKey, set[_Instruction]] = {}
    for found in _unit_links(items):
        instructions.setdefault(found.key, set()).add(found.instruction)
    return [
        UnitChange(*key, kind=_change_kind(found)) for key, found in sorted(instructions.items())
    ]


def repeals_from_items(items: Iterable[DumpItem]) -> list[Repeal]:
    """Zrušení aktů ze záznamů znění dumpu 001, podle aktů.

    Den zrušení se v dumpu opakuje u každého znění a nemusí se shodovat;
    platí ten z nejnovějšího vyhlášeného znění, jako při výběru rozsahu.
    """
    records = published_versions(version_record_from_item(item) for item in items)
    return [
        Repeal(act_id=eli_id(act_iri(act)), repealed_on=day)
        for act, day in sorted(repeal_days(records).items())
    ]


def act_catalog_from_dumps(directory: Path) -> ActCatalog:
    """Katalog z dumpů 001, 002 a 007 v adresáři, pod jmény, pod kterými je e-Sbírka vydává."""
    with open_dump(directory / ACTS_DUMP) as stream:
        acts = [act_from_item(item) for item in iter_dump_items(stream)]
    with open_dump(directory / AMENDMENT_LINKS_DUMP) as stream:
        amendments = amendments_from_items(iter_dump_items(stream))
    # Dump se čte podruhé, aby v paměti nebyly všechny vazby najednou.
    with open_dump(directory / AMENDMENT_LINKS_DUMP) as stream:
        unit_changes = unit_changes_from_items(iter_dump_items(stream))
    with open_dump(directory / VERSIONS_DUMP) as stream:
        repeals = repeals_from_items(iter_dump_items(stream))
    return ActCatalog(
        source_system=SOURCE_SYSTEM,
        acts=acts,
        amendments=amendments,
        repeals=repeals,
        unit_changes=unit_changes,
    )


def _amendment(item: DumpItem) -> Amendment | None:
    amended = item["znění-fragment-cíl"] or item["znění-fragment-zdroj"]
    if amended is None:
        return None
    amending_act_id = _act_id(item["znění-fragment-novela"]["iri"])
    amended_act_id = _act_id(amended["iri"])
    if amending_act_id == amended_act_id:
        return None
    return Amendment(
        amending_act_id=amending_act_id,
        amended_act_id=amended_act_id,
        effective_from=item["vazba-konsolidační-účinnost-od"],
    )


type _ChangeKey = tuple[str, UnitKind, str, str, str]
"""Akt, druh a číslo jednotky, den účinnosti a novela."""


@dataclass(frozen=True)
class _Instruction:
    """Novelizační instrukce vazby a jestli míří na celou jednotku."""

    name: str
    is_whole_unit: bool


@dataclass(frozen=True)
class _UnitLink:
    key: _ChangeKey
    instruction: _Instruction


def _change_kind(instructions: set[_Instruction]) -> UnitChangeKind:
    """Celá jednotka vložená, nebo zrušená (ne obojí), jinak změna; samé opravy jsou oprava."""
    inserted = _Instruction(_INSERTS, is_whole_unit=True) in instructions
    repealed = _Instruction(_REPEALS_PART, is_whole_unit=True) in instructions
    if inserted != repealed:
        return UnitChangeKind.INSERTED if inserted else UnitChangeKind.REPEALED
    if all(instruction.name == _CORRECTS for instruction in instructions):
        return UnitChangeKind.CORRECTED
    return UnitChangeKind.AMENDED


@dataclass(frozen=True)
class _UnitFragment:
    """Fragment znění a jednotka, ve které leží."""

    act_id: str
    unit: UnitKind
    number: str
    is_whole_unit: bool  # fragment je jednotka sama, ne její část


def _unit_links(items: Iterable[DumpItem]) -> Iterator[_UnitLink]:
    for item in items:
        amended = item["znění-fragment-cíl"] or item["znění-fragment-zdroj"]
        if amended is None:
            continue
        located = _unit_fragment(amended["iri"])
        amending_act_id = _act_id(item["znění-fragment-novela"]["iri"])
        if located is None or located.act_id == amending_act_id:
            continue
        key = (
            located.act_id,
            located.unit,
            located.number,
            item["vazba-konsolidační-účinnost-od"],
            amending_act_id,
        )
        instruction = _Instruction(
            item["cis-esb-typ-novelizační-instrukce-položka"], located.is_whole_unit
        )
        yield _UnitLink(key, instruction)


def _unit_fragment(fragment_iri: str) -> _UnitFragment | None:
    """Jednotka, ve které fragment leží, podle jeho cesty; None mimo jednotky."""
    iri = expand_iri(fragment_iri)
    if _DOCUMENT_MARKER not in iri:
        return None
    segments = iri.split(_DOCUMENT_MARKER, 1)[1].split("/")
    found = _article_segment(segments) or _attachment_segment(segments)
    if found is None:
        return None
    position, unit, number = found
    return _UnitFragment(_act_id(fragment_iri), unit, number, position == len(segments) - 1)


def _article_segment(segments: list[str]) -> tuple[int, UnitKind, str] | None:
    for position, segment in enumerate(segments):
        for marker, unit in _ARTICLE_MARKERS:
            if segment.startswith(marker):
                return position, unit, segment.removeprefix(marker)
    return None


def _attachment_segment(segments: list[str]) -> tuple[int, UnitKind, str] | None:
    for position, segment in enumerate(segments):
        if segment.startswith(_ATTACHMENT_MARKER):
            return position, UnitKind.ATTACHMENT, segment.removeprefix(_ATTACHMENT_MARKER)
    return None


def _act_id(fragment_iri: str) -> str:
    """IRI fragmentu → identifikátor aktu, jemuž fragment patří."""
    path = eli_id(expand_iri(fragment_iri))
    return "/".join(path.split("/")[:_ACT_ID_SEGMENTS])
