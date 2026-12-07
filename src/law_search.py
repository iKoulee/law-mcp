"""Způsoby hledání v tabulce chunků.

Server zná jen `SearchMethod`; vektorové hledání je jeho první implementace,
fulltextové a hybridní přibudou jako další (fáze 6, druhá část). Který způsob
server použije, se volí při spuštění podle jména z `SEARCH_METHODS`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from chunk_table import DISPLAY_COLUMNS, sql_string
from embedding import QueryEmbedder

type QueryEmbedderProvider = Callable[[], QueryEmbedder]


@dataclass(frozen=True)
class SearchScope:
    """Které řádky hledání bere v úvahu: znění účinná ke dni, případně jen jednoho aktu.

    `superseded` jsou znění, která sice ke dni platí, ale přednost má jiné znění téhož
    aktu: vyhlášený text vedle konsolidovaného znění (`effective_version`). Řádky si to
    samy nepoznají, vyhlášený text nemá konec platnosti.
    """

    day: date
    act_id: str | None = None
    superseded: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Hit:
    """Nalezený chunk a jeho podobnost s dotazem (0 až 1), když ji způsob hledání zná."""

    row: dict[str, Any]
    similarity: float | None


class SearchMethod(Protocol):
    """Způsob hledání: dotaz přirozeným jazykem → nejlepší chunky v rozsahu."""

    def search(self, query: str, scope: SearchScope, limit: int) -> list[Hit]: ...


class VectorSearch:
    """Kosinová podobnost vektoru dotazu s vektory chunků.

    Model pro dotazy se připojuje až při prvním hledání, protože načtení
    trvá a jiné nástroje serveru ho nepotřebují.
    """

    def __init__(self, table: Any, embedder: QueryEmbedderProvider) -> None:
        self._table = table
        self._embedder = embedder

    def search(self, query: str, scope: SearchScope, limit: int) -> list[Hit]:
        vector = self._embedder().embed_query(query)
        rows: list[dict[str, Any]] = (
            self._table.search(vector, vector_column_name="vector")
            .metric("cosine")
            .where(scope_filter(scope))
            .limit(limit)
            .select(DISPLAY_COLUMNS)
            .to_list()
        )
        # LanceDB vrací kosinovou vzdálenost (0 = shodné), ne podobnost.
        return [Hit(row=row, similarity=1 - row.pop("_distance")) for row in rows]


def scope_filter(scope: SearchScope) -> str:
    """SQL filtr řádků v rozsahu; hodnoty jsou literály, takže apostrof filtr nerozbije."""
    day = sql_string(scope.day.isoformat())
    conditions = [f"valid_from <= {day}", f"(valid_to IS NULL OR valid_to >= {day})"]
    if scope.act_id is not None:
        conditions.append(f"act_id = {sql_string(scope.act_id)}")
    if scope.superseded:
        excluded = ", ".join(sql_string(version_id) for version_id in sorted(scope.superseded))
        conditions.append(f"version_id NOT IN ({excluded})")
    return " AND ".join(conditions)


@dataclass(frozen=True)
class SearchResources:
    """Z čeho si způsob hledání vezme, co potřebuje: tabulku chunků a model pro dotazy."""

    table: Any
    embedder: QueryEmbedderProvider


def _vector_search(resources: SearchResources) -> SearchMethod:
    return VectorSearch(resources.table, resources.embedder)


# Jediné místo, které zná způsoby hledání; nový způsob je nová položka, ne větev v serveru.
SEARCH_METHODS: dict[str, Callable[[SearchResources], SearchMethod]] = {
    "vector": _vector_search,
}
DEFAULT_SEARCH_METHOD = "vector"
