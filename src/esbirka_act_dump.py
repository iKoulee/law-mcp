"""Katalog všech aktů z dumpů e-Sbírky: akty z 002, novely z konsolidačních vazeb 007.

Konsolidační vazba spojuje fragment novely s fragmentem znění, které novela
změnila: s novým fragmentem (cíl), a když ho novela zrušila, se starým (zdroj).
Den účinnosti vazby je začátek účinnosti nového znění.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from act_catalog import ActCatalog
from esbirka_dump import DumpItem, iter_dump_items, open_dump
from esbirka_model import ELI_BASE, SOURCE_SYSTEM, describe_act, eli_id
from esbirka_version_dump import expand_iri
from law_model import Act, Amendment

ACTS_DUMP = "002PravniAkt.json.gz"
AMENDMENT_LINKS_DUMP = "007PravniAktKonsolidacniVazba.json.gz"

# Identifikátor aktu jsou první čtyři segmenty cesty: „cz/sb/2012/89“.
_ACT_ID_SEGMENTS = 4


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


def act_catalog_from_dumps(directory: Path) -> ActCatalog:
    """Katalog z dumpů 002 a 007 v adresáři, pod jmény, pod kterými je e-Sbírka vydává."""
    with open_dump(directory / ACTS_DUMP) as stream:
        acts = [act_from_item(item) for item in iter_dump_items(stream)]
    with open_dump(directory / AMENDMENT_LINKS_DUMP) as stream:
        amendments = amendments_from_items(iter_dump_items(stream))
    return ActCatalog(source_system=SOURCE_SYSTEM, acts=acts, amendments=amendments)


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


def _act_id(fragment_iri: str) -> str:
    """IRI fragmentu → identifikátor aktu, jemuž fragment patří."""
    path = eli_id(expand_iri(fragment_iri))
    return "/".join(path.split("/")[:_ACT_ID_SEGMENTS])
