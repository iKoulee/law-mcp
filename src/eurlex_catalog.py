"""
Katalog Cellaru (Úřad pro publikace EU): akty EU a jejich konsolidovaná znění.

Dotazy jdou přes injektovaný `SparqlClient`, takže v testech se dá endpoint
nahradit nahranými odpověďmi. Každý dotaz je ukotvený na přesný literál CELEX:
tak trvá desetiny sekundy, kdežto hledání podle začátku řetězce desítky sekund.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from eurlex_model import (
    CELEX_RESOURCE_PREFIX,
    CellarAct,
    CellarApplicationDay,
    CellarCorrection,
    CellarError,
    ConsolidatedResource,
    ConsolidatedVersion,
    require_celex,
)
from law_model import ApplicationKind
from sparql_client import Row, SparqlClient

SPARQL_ENDPOINT = "https://publications.europa.eu/webapi/rdf/sparql"
# Cellar vede konec platnosti aktu, který platí bez určeného konce, jako tento den.
_OPEN_END = "9999-12-31"
_CZECH = "http://publications.europa.eu/resource/authority/language/CES"
_PREFIXES = """
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
    PREFIX owl: <http://www.w3.org/2002/07/owl#>
    PREFIX annotation: <http://publications.europa.eu/ontology/annotation#>
"""
_CDM = "http://publications.europa.eu/ontology/cdm#"
_ENTRY_INTO_FORCE = f"{_CDM}resource_legal_date_entry-into-force"
_TRANSPOSITION = f"{_CDM}directive_date_transposition"
# Kódy poznámek ke dnům (tabulky fd_335 a fd_361 Úřadu pro publikace) jsou ve tvaru
# „{KÓD|IRI}“; za nimi stojí číslo článku: „{MA/PART|…} {V|…} {ART|…} 113(a)“.
_NOTE_CODE = re.compile(r"\{([^|}]+)\|[^}]*\}")
_APPLICATION = "MA"  # den použitelnosti (mise en application); EV je vstup v platnost
_PART = "MA/PART"  # použitelnost jen části aktu
_ARTICLE = "ART"
_TRANSPOSITION_KINDS = {
    "ADOPTION": ApplicationKind.TRANSPOSITION_ADOPTION,
    "APPLICATION": ApplicationKind.TRANSPOSITION_APPLICATION,
}
# Článek, odstavec za tečkou a písmeno v závorce: „52.2“, „113(a)“.
_ARTICLE_NUMBER = re.compile(
    r"(?P<article>\d+[a-z]*)(?:\.(?P<paragraph>\d+[a-z]*))?(?:\((?P<point>[a-z0-9]+)\))?"
)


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

    def application_days(self, celexes: Sequence[str]) -> list[CellarApplicationDay]:
        """Dny použitelnosti aktů a jejich částí a dny provedení směrnic, s článkem."""
        values = " ".join(_celex_literal(celex) for celex in celexes)
        rows = self._client.select(f"""{_PREFIXES}
            SELECT ?celex ?document_date ?property ?day ?type ?comment WHERE {{
              VALUES ?celex {{ {values} }}
              VALUES ?property {{
                cdm:resource_legal_date_entry-into-force cdm:directive_date_transposition
              }}
              ?work cdm:resource_legal_id_celex ?celex ;
                    ?property ?day .
              OPTIONAL {{ ?work cdm:work_date_document ?document_date }}
              ?axiom owl:annotatedSource ?work ;
                     owl:annotatedProperty ?property ;
                     owl:annotatedTarget ?day .
              OPTIONAL {{ ?axiom annotation:type_of_date ?type }}
              OPTIONAL {{ ?axiom annotation:comment_on_date ?comment }}
            }}
        """)
        days = {day for row in rows if (day := _application_day(row)) is not None}
        order = {celex: position for position, celex in enumerate(celexes)}
        return sorted(days, key=lambda day: (order.get(day.act_celex, 0), day.day, day.kind))

    def corrections(self, celexes: Sequence[str]) -> list[CellarCorrection]:
        """Opravy aktů, které mají český text, od nejstarší.

        Oprava se týká jen jazykových verzí, které u ní Cellar vede; ostatní
        opravují text v jiných jazycích.
        """
        values = " ".join(_celex_literal(celex) for celex in celexes)
        rows = self._client.select(f"""{_PREFIXES}
            SELECT ?celex ?correction_celex ?eli ?document_date WHERE {{
              VALUES ?celex {{ {values} }}
              ?work cdm:resource_legal_id_celex ?celex .
              ?correction cdm:resource_legal_corrects_resource_legal ?work ;
                          cdm:resource_legal_id_celex ?correction_celex ;
                          cdm:work_date_document ?document_date .
              OPTIONAL {{ ?correction cdm:resource_legal_eli ?eli }}
              FILTER EXISTS {{
                ?expression cdm:expression_belongs_to_work ?correction ;
                            cdm:expression_uses_language <{_CZECH}> .
              }}
            }}
        """)
        corrections = {_correction(row) for row in rows}
        order = {celex: position for position, celex in enumerate(celexes)}
        return sorted(
            corrections,
            key=lambda correction: (
                order.get(correction.act_celex, 0),
                correction.published_on,
                correction.celex,
            ),
        )


def _correction(row: Row) -> CellarCorrection:
    celex = row["correction_celex"]
    return CellarCorrection(
        act_celex=row["celex"],
        celex=celex,
        eli=row.get("eli", f"{CELEX_RESOURCE_PREFIX}{celex}"),
        published_on=row["document_date"],
    )


def _application_day(row: Row) -> CellarApplicationDay | None:
    """Den použitelnosti z řádku; None pro vstup v platnost a pro den před datem dokumentu.

    Den před datem dokumentu je chyba dat: DSA má použitelnost od 2022-02-17 místo 2024-02-17.
    """
    kind = _application_kind(row)
    if kind is None or row["day"] < row.get("document_date", row["day"]):
        return None
    return CellarApplicationDay(
        act_celex=row["celex"],
        day=row["day"],
        kind=kind,
        provision=_provision(row.get("comment", "")),
    )


def _application_kind(row: Row) -> ApplicationKind | None:
    codes = _NOTE_CODE.findall(row.get("comment", ""))
    if row["property"] == _TRANSPOSITION:
        return next((_TRANSPOSITION_KINDS[c] for c in codes if c in _TRANSPOSITION_KINDS), None)
    if row["property"] != _ENTRY_INTO_FORCE or _NOTE_CODE.findall(row.get("type", "")) != [
        _APPLICATION
    ]:
        return None
    return ApplicationKind.PART if _PART in codes else ApplicationKind.ACT


def _provision(comment: str) -> str:
    """„{V|…} {ART|…} 113(a)“ → „čl. 113 písm. a)“; bez článku prázdné."""
    if _ARTICLE not in _NOTE_CODE.findall(comment):
        return ""
    number = _NOTE_CODE.sub("", comment).strip()
    match = _ARTICLE_NUMBER.fullmatch(number)
    if match is None:
        return f"čl. {number}"
    provision = f"čl. {match['article']}"
    if match["paragraph"]:
        provision += f" odst. {match['paragraph']}"
    if match["point"]:
        provision += f" písm. {match['point']})"
    return provision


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
