"""
Katalog e-Sbírky: dotazy na akt, jeho znění a strom fragmentů znění.

Dotazy jde přes injektovaný `SparqlClient`, takže v testech se dá endpoint
nahradit nahranými odpověďmi.
"""

from __future__ import annotations

from datetime import date

from esbirka_fragments import CatalogError, RawFragment, fragment_tree
from esbirka_model import ELI_BASE, SOURCE_SYSTEM, Fragment, Version, eli_id
from esbirka_sparql import Row, SparqlClient
from law_model import Act

VOCAB = "https://slovník.gov.cz/datový/sbírka/pojem/"
JURISDICTION = "cz"
# Výpadek endpointu a znění, které text opravdu nemá, vypadají v odpovědi stejně.
NO_TEXT_HINT = (
    "Buď endpoint dočasně nevrací texty (zkus to později), nebo znění v e-Sbírce žádný text nemá."
)


class EsbirkaCatalog:
    """Čte akty, znění a fragmenty z otevřených dat e-Sbírky."""

    def __init__(self, client: SparqlClient) -> None:
        self._client = client

    def act(self, act: str) -> Act:
        """Popis aktu: citace z e-Sbírky, sbírka, rok a číslo z jeho klíče."""
        iri = act_iri(act)
        rows = self._client.select(f"""
            PREFIX s: <{VOCAB}>
            SELECT ?citation WHERE {{ <{iri}> s:citace-právního-aktu ?citation }}
        """)
        if not rows:
            raise CatalogError(f"Akt {act!r} v e-Sbírce nenalezen.")
        collection, year, number = act.split("/")
        return Act(
            act_id=eli_id(iri),
            source_system=SOURCE_SYSTEM,
            source_key=act,
            source_iri=iri,
            jurisdiction=JURISDICTION,
            collection=collection,
            year=int(year),
            number=number,
            citation=rows[0]["citation"],
        )

    def versions(self, act: str) -> list[Version]:
        rows = self._client.select(f"""
            PREFIX s: <{VOCAB}>
            SELECT ?version ?valid_from ?valid_to WHERE {{
              <{act_iri(act)}> s:má-znění ?version .
              OPTIONAL {{ ?version s:účinnost-znění-od ?valid_from }}
              OPTIONAL {{ ?version s:účinnost-znění-do ?valid_to }}
            }}
        """)
        versions = [_version_from_row(row) for row in rows]
        return sorted(versions, key=lambda version: version.valid_from)

    def fragments(self, version: Version) -> list[Fragment]:
        """Celý strom fragmentů znění, seřazený v pořadí dokumentu."""
        rows = self._client.select(f"""
            PREFIX s: <{VOCAB}>
            SELECT ?node ?citation ?hierarchy ?fragment ?kind ?text WHERE {{
              <{version.iri}> s:má-fragment-znění ?node .
              ?node s:hierarchie-fragmentu-znění-právního-aktu ?hierarchy ;
                    s:obsahuje-fragment ?fragment .
              ?fragment s:má-typ-fragmentu ?kind .
              OPTIONAL {{ ?node s:citace-označení-fragmentu-znění-právního-aktu ?citation }}
              OPTIONAL {{ ?fragment s:text-fragmentu ?text }}
            }}
        """)
        return fragment_tree(version, [_raw_fragment(row) for row in rows], NO_TEXT_HINT)


def act_iri(act: str) -> str:
    """'sb/2012/89' → IRI aktu v e-Sbírce."""
    return f"{ELI_BASE}{JURISDICTION}/{act}"


def pick_version(versions: list[Version], day: date) -> Version:
    """Vybere znění účinné k danému dni.

    Vyhlášené znění nemá konec účinnosti, takže formálně „platí“ i vedle
    konsolidovaných znění. Použije se jen tam, kde žádné konsolidované není.
    """
    effective = [version for version in versions if version.is_effective_on(day)]
    if not effective:
        raise CatalogError(f"K datu {day.isoformat()} není účinné žádné znění.")
    return max(effective, key=lambda version: (not version.is_promulgated, version.valid_from))


def _last_segment(iri: str) -> str:
    return iri.rsplit("/", 1)[-1]


def _version_from_row(row: Row) -> Version:
    return Version(
        iri=row["version"],
        valid_from=row.get("valid_from") or _last_segment(row["version"]),
        valid_to=row.get("valid_to"),
    )


def _raw_fragment(row: Row) -> RawFragment:
    return RawFragment(
        node_iri=row["node"],
        hierarchy=row["hierarchy"],
        kind=_last_segment(row["kind"]),
        fragment_id=int(_last_segment(row["fragment"])),
        citation=row.get("citation"),
        markup=row.get("text"),
    )
