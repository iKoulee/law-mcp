"""
Strom fragmentů znění nezávisle na tom, odkud přišel.

Fragmenty čte SPARQL endpoint (`esbirka_catalog`) i úložiště složené
z hromadných dumpů (`esbirka_fragment_store`). Oba zdroje dávají surové
fragmenty ve stejném tvaru a tady se z nich skládá strom pro chunker.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from esbirka_markup import clean_text, footnote_references, header_line_count
from esbirka_model import Fragment, HierKey, Version


class CatalogError(LookupError):
    """E-Sbírka nemá, co se po ní chce: akt, znění účinné k danému dni nebo text znění."""


class EmptyVersionError(CatalogError):
    """Ke znění není žádný text, ať už kvůli výpadku zdroje, nebo proto, že znění text nemá."""


@dataclass(frozen=True)
class RawFragment:
    """Uzel znění s textem, jak ho dává zdroj, ještě bez očištění markupu."""

    node_iri: str  # plné IRI uzlu, začíná IRI znění
    hierarchy: str  # "/2/1/3/"
    kind: str  # typ fragmentu z číselníku (Paragraf, Odstavec_Dc…)
    fragment_id: int
    citation: str | None = None
    markup: str | None = None


def fragment_tree(
    version: Version, raw_fragments: Sequence[RawFragment], no_text_hint: str
) -> list[Fragment]:
    """Fragmenty znění v pořadí dokumentu; znění bez textu odmítne.

    `no_text_hint` vysvětluje, co prázdné znění u daného zdroje znamená.
    """
    _require_text(version, raw_fragments, no_text_hint)
    fragments = [_fragment(raw, version) for raw in raw_fragments]
    return sorted(fragments, key=lambda fragment: fragment.key)


def parse_hierarchy(value: str) -> HierKey:
    """'/2/1/3/' → ((2,), (1,), (3,)). Podporuje i tečkované úrovně ('1.5')."""
    return tuple(
        tuple(int(part) for part in level.split("."))
        for level in value.strip("/").split("/")
        if level
    )


def _require_text(
    version: Version, raw_fragments: Sequence[RawFragment], no_text_hint: str
) -> None:
    """Odmítne znění bez textů: chunker by z něj přepsal dobrý výstup prázdným."""
    if not raw_fragments:
        raise EmptyVersionError(
            f"Znění {version.iri} nemá v e-Sbírce žádný fragment. {no_text_hint}"
        )
    if not any(raw.markup for raw in raw_fragments):
        raise EmptyVersionError(
            f"Znění {version.iri}: žádný z {len(raw_fragments)} fragmentů nemá v e-Sbírce text. "
            f"{no_text_hint}"
        )


def _fragment(raw: RawFragment, version: Version) -> Fragment:
    markup = raw.markup or ""
    return Fragment(
        path=raw.node_iri.removeprefix(version.iri),
        key=parse_hierarchy(raw.hierarchy),
        kind=raw.kind,
        fragment_id=raw.fragment_id,
        citation=raw.citation or "",
        text=clean_text(markup),
        footnote_refs=footnote_references(markup),
        header_lines=header_line_count(markup),
    )
