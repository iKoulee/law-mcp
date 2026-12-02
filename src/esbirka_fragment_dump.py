"""
Uzly stromu znění z dumpu 003 (PravniAktZneniFragment) a texty fragmentů
z dumpu 004 (PravniAktFragment).

Uzel nese pozici ve stromu znění a odkazuje na text přes `fragment-id`;
text a typ fragmentu jsou až v dumpu 004. Nezměněný text sdílí víc znění.
"""

from __future__ import annotations

from dataclasses import dataclass

from esbirka_dump import DumpItem
from esbirka_version_dump import expand_iri


@dataclass(frozen=True)
class DumpNode:
    """Uzel stromu jednoho znění, jak ho popisuje dump 003."""

    document_id: int  # dokument znění; jedno IRI znění může mít víc dokumentů
    iri: str  # plné IRI uzlu
    hierarchy: str  # "/2/1/3/"
    citation: str | None  # "§ 6 odst. 1"; None u nadpisů a virtuálních uzlů
    fragment_id: int  # text uzlu v dumpu 004; má ho každý uzel, i virtuální


@dataclass(frozen=True)
class DumpText:
    """Text fragmentu a jeho typ, jak je popisuje dump 004."""

    fragment_id: int
    kind: str  # typ fragmentu z číselníku (Paragraf, Odstavec_Dc…)
    markup: str | None  # text s inline značkami; None u virtuálních uzlů


def node_from_item(item: DumpItem) -> DumpNode:
    return DumpNode(
        document_id=item["znění-dokument-id"],
        iri=expand_iri(item["iri"]),
        hierarchy=item["znění-fragment-hierarchie"],
        citation=item["znění-fragment-citace"],
        fragment_id=item["právní-akt-fragment"]["fragment-id"],
    )


def text_from_item(item: DumpItem) -> DumpText:
    return DumpText(
        fragment_id=item["fragment-id"],
        kind=item["cis-esb-typ-fragmentu-položka"],
        markup=item["fragment-text"],
    )
