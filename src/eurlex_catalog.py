"""
Katalog Cellaru (Úřad pro publikace EU): akty EU a jejich konsolidovaná znění.

Dotazy jdou přes injektovaný `SparqlClient`, takže v testech se dá endpoint
nahradit nahranými odpověďmi. Každý dotaz je ukotvený na přesný literál CELEX:
tak trvá desetiny sekundy, kdežto hledání podle začátku řetězce desítky sekund.
"""

from __future__ import annotations

from collections.abc import Sequence

from eurlex_model import (
    CellarAct,
    CellarError,
    ConsolidatedResource,
    ConsolidatedVersion,
    require_celex,
)
from sparql_client import Row, SparqlClient

SPARQL_ENDPOINT = "https://publications.europa.eu/webapi/rdf/sparql"
# Cellar vede konec platnosti aktu, který platí bez určeného konce, jako tento den.
_OPEN_END = "9999-12-31"
_CZECH = "http://publications.europa.eu/resource/authority/language/CES"
_PREFIXES = """
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""


class CellarCatalog:
    """Čte akty EU a jejich konsolidovaná znění z Cellaru."""

    def __init__(self, client: SparqlClient) -> None:
        self._client = client

    def acts(self, celexes: Sequence[str]) -> list[CellarAct]:
        """Akty daných čísel CELEX v daném pořadí, jedním dotazem."""
        values = " ".join(_celex_literal(celex) for celex in celexes)
        rows = self._client.select(f"""{_PREFIXES}
            SELECT ?celex ?eli ?title ?document_date ?entry_into_force ?end_of_validity WHERE {{
              VALUES ?celex {{ {values} }}
              ?work cdm:resource_legal_id_celex ?celex .
              OPTIONAL {{ ?work cdm:resource_legal_eli ?eli }}
              OPTIONAL {{ ?work cdm:work_date_document ?document_date }}
              OPTIONAL {{ ?work cdm:resource_legal_date_entry-into-force ?entry_into_force }}
              OPTIONAL {{ ?work cdm:resource_legal_date_end-of-validity ?end_of_validity }}
              OPTIONAL {{
                ?expression cdm:expression_belongs_to_work ?work ;
                            cdm:expression_uses_language <{_CZECH}> ;
                            cdm:expression_title ?title .
              }}
            }}
        """)
        return _cellar_acts(celexes, rows)

    def consolidated_versions(self, celex: str) -> list[ConsolidatedVersion]:
        """Konsolidovaná znění aktu od nejstaršího."""
        rows = self._client.select(f"""{_PREFIXES}
            SELECT ?version_celex ?valid_from ?consolidated_celex ?consolidated_eli WHERE {{
              ?work cdm:resource_legal_id_celex {_celex_literal(celex)} .
              ?version cdm:act_consolidated_based_on_resource_legal ?work ;
                       cdm:act_consolidated_date ?valid_from ;
                       cdm:resource_legal_id_celex ?version_celex .
              OPTIONAL {{
                ?version cdm:act_consolidated_consolidates_resource_legal ?consolidated .
                ?consolidated cdm:resource_legal_id_celex ?consolidated_celex .
                OPTIONAL {{ ?consolidated cdm:resource_legal_eli ?consolidated_eli }}
              }}
            }}
        """)
        return _consolidated_versions(rows)


def _consolidated_versions(rows: list[Row]) -> list[ConsolidatedVersion]:
    # Řádek je jedna dvojice znění a toho, co zapracovává.
    valid_from: dict[str, str] = {}
    consolidates: dict[str, list[ConsolidatedResource]] = {}
    for row in rows:
        version = row["version_celex"]
        valid_from[version] = row["valid_from"]
        resources = consolidates.setdefault(version, [])
        if "consolidated_celex" in row:
            resources.append(
                ConsolidatedResource(row["consolidated_celex"], row.get("consolidated_eli"))
            )
    versions = [
        ConsolidatedVersion(version, valid_from[version], tuple(consolidates[version]))
        for version in valid_from
    ]
    return sorted(versions, key=lambda version: version.valid_from)


def _celex_literal(celex: str) -> str:
    return f'"{require_celex(celex)}"^^xsd:string'


def _cellar_acts(celexes: Sequence[str], rows: list[Row]) -> list[CellarAct]:
    by_celex: dict[str, list[Row]] = {}
    for row in rows:
        by_celex.setdefault(row["celex"], []).append(row)
    unknown = [celex for celex in celexes if celex not in by_celex]
    if unknown:
        raise CellarError(f"Cellar nezná akty {', '.join(unknown)}.")
    return [_cellar_act(celex, by_celex[celex]) for celex in celexes]


def _cellar_act(celex: str, rows: list[Row]) -> CellarAct:
    # Řádek je jedna kombinace vícehodnotových údajů aktu (dní vstupu v platnost).
    end_of_validity = rows[0].get("end_of_validity")
    return CellarAct(
        celex=celex,
        eli=_required(celex, rows, "eli", "ELI díla")[0],
        title=_required(celex, rows, "title", "český název")[0],
        entered_into_force=_entry_into_force(celex, rows),
        end_of_validity=None if end_of_validity == _OPEN_END else end_of_validity,
    )


def _entry_into_force(celex: str, rows: list[Row]) -> str:
    """Nejdřívější den vstupu v platnost, který není dřív než datum dokumentu.

    Další dny bývají dny použitelnosti částí aktu, v platnost akt vstoupil nejdřív.
    Den před datem dokumentu je chyba dat: DSA má vedle 2022-11-16 i 2022-02-17,
    ačkoli je ze dne 2022-10-19.
    """
    days = _required(celex, rows, "entry_into_force", "den vstupu v platnost")
    document_dates = [row["document_date"] for row in rows if "document_date" in row]
    if not document_dates:
        return min(days)
    document_date = min(document_dates)
    possible = [day for day in days if day >= document_date]
    if not possible:
        raise CellarError(
            f"Akt {celex} nemá v Cellaru den vstupu v platnost od data dokumentu {document_date}."
        )
    return min(possible)


def _required(celex: str, rows: list[Row], name: str, description: str) -> list[str]:
    values = [row[name] for row in rows if name in row]
    if not values:
        raise CellarError(f"Akt {celex} nemá v Cellaru {description}.")
    return values
