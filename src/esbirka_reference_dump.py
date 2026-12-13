"""Odkazy mezi ustanoveními z dumpu 008 (PravniAktOdkaz).

Záznam odkazu spojuje zdrojový fragment znění (`znění-fragment-zdroj`, s id
dokumentu znění) se seznamem cílů: uzlem jiného nebo téhož znění, nebo celým
dokumentem aktu. Jednotku zdroje i cíle dá cesta uzlu (`esbirka_unit_path`);
cíl se jmenuje aktem a jednotkou bez znění, protože odkaz platí pro předpis,
ne pro jedno jeho znění.
"""

from __future__ import annotations

from dataclasses import dataclass

from esbirka_dump import DumpItem
from esbirka_model import eli_id
from esbirka_unit_path import UnitPosition, unit_position
from esbirka_version_dump import expand_iri
from law_model import Reference, ReferenceKind

REFERENCES_DUMP = "008PravniAktOdkaz.json.gz"
_DOCUMENT_MARKER = "/dokument"
# Typ vazby, kterým jednotka jmenuje svůj prováděcí předpis; ostatní typy jsou prosté odkazy.
_IMPLEMENTING = "PROVADECI"
# Text poznámky pod čarou je už v chunku jednotky; odkaz na ni nic nespojuje.
_FOOTNOTE = "POZNAMKA"


@dataclass(frozen=True)
class DumpReference:
    """Odkaz a dokument znění, ze kterého vede."""

    document_id: int
    reference: Reference


def references_from_item(item: DumpItem) -> list[DumpReference]:
    """Záznam dumpu 008 → odkaz na každý cíl, který jednotku zdroje s něčím spojuje."""
    source = item["znění-fragment-zdroj"]
    link_type = item["cis-esb-typ-vazba-odkazu-položka"]
    if source is None or link_type == _FOOTNOTE:
        return []
    source_act_id, source_path = _location(source["iri"])
    source_position = unit_position(source_path)
    if source_position is None:
        return []
    origin = _Origin(source_act_id, source_position, _kind(link_type), item["odkaz-citace-cíl"])
    return [
        DumpReference(source["znění-dokument-id"], reference)
        for target in item["znění-fragment-cíl"] or []
        if (reference := origin.reference_to(target["iri"])) is not None
    ]


@dataclass(frozen=True)
class _Origin:
    """Jednotka, ze které odkazy záznamu vedou, a co o nich záznam říká."""

    act_id: str
    position: UnitPosition
    kind: ReferenceKind
    citation: str

    def reference_to(self, target_iri: str) -> Reference | None:
        """Odkaz na cíl; None pro cíl mimo jednotku uvnitř aktu a pro cíl ve vlastní jednotce."""
        target_act_id, target_path = _location(target_iri)
        target = unit_position(target_path)
        if target is None and target_path:
            # Část, hlava nebo poznámka: cíl uvnitř aktu, ale mimo jednotku.
            return None
        if target is not None and self._contains(target_act_id, target):
            # Odkaz na vlastní odstavec jednotku s ničím dalším nespojuje.
            return None
        return Reference(
            unit=self.position.unit,
            number=self.position.number,
            target_act_id=target_act_id,
            target_unit=target.unit if target else None,
            target_number=target.number if target else None,
            kind=self.kind,
            citation=self.citation,
        )

    def _contains(self, act_id: str, position: UnitPosition) -> bool:
        return act_id == self.act_id and (position.unit, position.number) == (
            self.position.unit,
            self.position.number,
        )


def _kind(link_type: str) -> ReferenceKind:
    if link_type == _IMPLEMENTING:
        return ReferenceKind.IMPLEMENTING
    return ReferenceKind.REFERENCE


def _location(fragment_iri: str) -> tuple[str, str]:
    """IRI fragmentu → akt a cesta uzlu ve znění (prázdná pro celý dokument)."""
    version_path, node_path = eli_id(expand_iri(fragment_iri)).split(_DOCUMENT_MARKER, 1)
    return version_path.rsplit("/", 1)[0], node_path.removeprefix("/")
