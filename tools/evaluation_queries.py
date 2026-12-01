"""Sada testovacích dotazů se známými správnými jednotkami.

Soubor TOML má verzi sady a tabulky `[[query]]`:

    version = "v1"

    [[query]]
    id = "oz-vypoved-najmu"
    category = "lay"
    text = "Pronajímatel mi chce dát výpověď z bytu"
    relevant = ["cz/sb/2012/89:paragraf:2288"]
    note = "nepovinná poznámka, proč je správná právě tahle jednotka"

Správné jednotky se zapisují jako `AKT:JEDNOTKA:ČÍSLO`, tedy bez ohledu na znění
a na dělení jednotky na části.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from law_model import UnitRef

_QUERIES_KEY = "query"
_VERSION_KEY = "version"
_QUERY_FIELDS = frozenset({"id", "category", "text", "relevant", "note"})


class QuerySetError(ValueError):
    """Soubor s dotazy nejde přečíst nebo některý dotaz nemá očekávaný tvar."""


class QueryCategory(StrEnum):
    """Čím je dotaz pro vyhledávání těžký; metriky se počítají i po kategoriích."""

    LAY = "lay"  # laický popis situace
    LEGAL_TERM = "legal_term"  # právní termín, který v ustanovení je
    PARAPHRASE = "paraphrase"  # parafráze beze slov shodných s ustanovením
    KEYWORD = "keyword"  # krátké heslo
    NO_DIACRITICS = "no_diacritics"  # česky bez diakritiky
    ENGLISH = "english"  # anglický dotaz na český text
    CROSS_ACT = "cross_act"  # podobná úprava je ve více předpisech, správný je jeden
    ARTICLE_OR_ATTACHMENT = "article_or_attachment"  # odpověď je článek nebo příloha


@dataclass(frozen=True)
class Query:
    """Dotaz a jednotky, které jsou na něj správnou odpovědí."""

    id: str
    category: QueryCategory
    text: str
    relevant: frozenset[UnitRef]


@dataclass(frozen=True)
class QuerySet:
    """Dotazy jedné verze sady a otisk souboru, ze kterého pocházejí."""

    version: str
    sha256: str
    queries: tuple[Query, ...]


def read_query_set(path: Path) -> QuerySet:
    content = path.read_bytes()
    try:
        version, queries = _parse(content.decode("utf-8"))
    except QuerySetError as error:
        raise QuerySetError(f"{path.name}: {error}") from error
    return QuerySet(version=version, sha256=hashlib.sha256(content).hexdigest(), queries=queries)


def _parse(text: str) -> tuple[str, tuple[Query, ...]]:
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise QuerySetError(f"neplatný TOML: {error}") from error
    _reject_unknown_fields(document, frozenset({_VERSION_KEY, _QUERIES_KEY}))
    entries = document.get(_QUERIES_KEY, [])
    if not isinstance(entries, list):
        raise QuerySetError(f"{_QUERIES_KEY} musí být seznam tabulek [[{_QUERIES_KEY}]]")
    queries = tuple(_query(entry, position) for position, entry in enumerate(entries, start=1))
    if not queries:
        raise QuerySetError("neobsahuje žádný dotaz")
    _reject_duplicate_ids(queries)
    return _text(document, _VERSION_KEY), queries


def _query(entry: Mapping[str, object], position: int) -> Query:
    identifier = entry.get("id")
    name = identifier if isinstance(identifier, str) else f"č. {position}"
    try:
        _reject_unknown_fields(entry, _QUERY_FIELDS)
        return Query(
            id=_text(entry, "id"),
            category=_category(_text(entry, "category")),
            text=_text(entry, "text"),
            relevant=_relevant_units(_required(entry, "relevant")),
        )
    except QuerySetError as error:
        raise QuerySetError(f"dotaz {name}: {error}") from error


def _category(name: str) -> QueryCategory:
    try:
        return QueryCategory(name)
    except ValueError:
        known = ", ".join(QueryCategory)
        raise QuerySetError(f"neznámá kategorie {name!r} (známé: {known})") from None


def _relevant_units(value: object) -> frozenset[UnitRef]:
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise QuerySetError("pole relevant musí být seznam textů AKT:JEDNOTKA:ČÍSLO")
    if not value:
        raise QuerySetError("nemá žádnou správnou jednotku")
    try:
        return frozenset(UnitRef.parse(entry) for entry in value)
    except ValueError as error:
        raise QuerySetError(str(error)) from error


def _reject_unknown_fields(entry: Mapping[str, object], known: frozenset[str]) -> None:
    unknown = sorted(set(entry) - known)
    if unknown:
        raise QuerySetError(f"neznámé pole: {', '.join(unknown)}")


def _reject_duplicate_ids(queries: Sequence[Query]) -> None:
    seen: set[str] = set()
    for query in queries:
        if query.id in seen:
            raise QuerySetError(f"duplicitní ID dotazu {query.id}")
        seen.add(query.id)


def _required(entry: Mapping[str, object], key: str) -> object:
    if key not in entry:
        raise QuerySetError(f"chybí pole {key}")
    return entry[key]


def _text(entry: Mapping[str, object], key: str) -> str:
    value = _required(entry, key)
    if not isinstance(value, str):
        raise QuerySetError(f"pole {key} musí být text")
    return value
