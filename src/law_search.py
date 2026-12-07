"""Způsoby hledání v tabulce chunků.

Server zná jen `SearchMethod`: vektorové hledání podle podobnosti s dotazem,
fulltextové podle termů dotazu (BM25) a hybridní, které jejich pořadí sloučí.
Který způsob server použije, se volí při spuštění podle jména z `SEARCH_METHODS`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from chunk_table import (
    DISPLAY_COLUMNS,
    SEARCH_TEXT_COLUMN,
    VECTOR_COLUMN,
    VECTOR_METRIC,
    sql_string,
)
from embedding import QueryEmbedder
from fulltext_analysis import ANALYZER, search_terms

type QueryEmbedderProvider = Callable[[], QueryEmbedder]

# Kolikrát víc kandidátů z ANN indexu se přepočítá s plnými vektory. Kvantizace pořadí
# blízkých kandidátů trochu zamíchá; s pětinásobkem bylo prvních 20 chunků stejných jako
# při přesném hledání (měřeno 7. 12. 2026 na 180 tisících řádků).
REFINE_FACTOR = 5

# Kolik výsledků si hybridní hledání vezme od každého způsobu, než je sloučí
HYBRID_CANDIDATES = 50
# Konstanta reciproční fúze pořadí (Cormack a kol., 2009): tlumí váhu prvních míst,
# takže výsledek, který oba způsoby řadí vysoko, předběhne první místo jen jednoho z nich.
RRF_RANK_CONSTANT = 60


class IncompatibleIndexError(RuntimeError):
    """Fulltextový index databáze vznikl jinou analýzou textu, než jakou má tento kód."""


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
            self._table.search(vector, vector_column_name=VECTOR_COLUMN)
            .metric(VECTOR_METRIC)
            .refine_factor(REFINE_FACTOR)
            .where(scope_filter(scope))
            .limit(limit)
            .select(DISPLAY_COLUMNS)
            .to_list()
        )
        # LanceDB vrací kosinovou vzdálenost (0 = shodné), ne podobnost.
        return [Hit(row=row, similarity=1 - row.pop("_distance")) for row in rows]


class FulltextSearch:
    """Termy dotazu v termech chunků, seřazené podle BM25 fulltextového indexu LanceDB.

    Dotaz projde stejnou analýzou jako text při indexaci, takže najde i jiný tvar
    slova a dotaz psaný bez diakritiky. Skóre BM25 není podobnost, `Hit` ji nenese.
    """

    def __init__(self, table: Any) -> None:
        self._table = table

    def search(self, query: str, scope: SearchScope, limit: int) -> list[Hit]:
        terms = search_terms(query)
        if not terms:
            return []
        rows: list[dict[str, Any]] = (
            self._table.search(" ".join(terms), query_type="fts", fts_columns=SEARCH_TEXT_COLUMN)
            .where(scope_filter(scope), prefilter=True)
            .limit(limit)
            .select([*DISPLAY_COLUMNS, "_score"])
            .to_list()
        )
        for row in rows:
            del row["_score"]
        return [Hit(row=row, similarity=None) for row in rows]


class HybridSearch:
    """Pořadí vektorového a fulltextového hledání sloučená reciproční fúzí.

    Každý způsob dodá víc kandidátů, než se vrátí, aby se do výsledku dostal
    i chunk, který jeden způsob řadí hlouběji a druhý vysoko.
    """

    def __init__(
        self, vector: SearchMethod, fulltext: SearchMethod, candidates: int = HYBRID_CANDIDATES
    ) -> None:
        self._methods = (vector, fulltext)
        self._candidates = candidates

    def search(self, query: str, scope: SearchScope, limit: int) -> list[Hit]:
        depth = max(limit, self._candidates)
        rankings = [method.search(query, scope, depth) for method in self._methods]
        return reciprocal_rank_fusion(rankings, limit)


def reciprocal_rank_fusion(rankings: Sequence[Sequence[Hit]], limit: int) -> list[Hit]:
    """Chunky podle součtu 1 / (k + pořadí) ze všech pořadí; podobnost ze způsobu, který ji zná."""
    scores: dict[str, float] = {}
    hits: dict[str, Hit] = {}
    for ranking in rankings:
        for rank, found in enumerate(ranking, start=1):
            chunk_id = found.row["id"]
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_RANK_CONSTANT + rank)
            if chunk_id not in hits or hits[chunk_id].similarity is None:
                hits[chunk_id] = found
    best = sorted(scores, key=lambda chunk_id: -scores[chunk_id])[:limit]
    return [hits[chunk_id] for chunk_id in best]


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
    """Z čeho si způsob hledání vezme, co potřebuje.

    Tabulka chunků, model pro dotazy a jméno analýzy textu, kterou vznikl
    fulltextový index tabulky (z manifestu databáze).
    """

    table: Any
    embedder: QueryEmbedderProvider
    analyzer: str


def _vector_search(resources: SearchResources) -> SearchMethod:
    return VectorSearch(resources.table, resources.embedder)


def _fulltext_search(resources: SearchResources) -> SearchMethod:
    _require_analyzer(resources.analyzer)
    return FulltextSearch(resources.table)


def _hybrid_search(resources: SearchResources) -> SearchMethod:
    return HybridSearch(_vector_search(resources), _fulltext_search(resources))


def _require_analyzer(analyzer: str) -> None:
    """Dotaz se analyzuje touto analýzou; termy indexu z jiné by mu neodpovídaly."""
    if analyzer != ANALYZER:
        raise IncompatibleIndexError(
            f"Fulltextový index vznikl analýzou textu {analyzer}, tento kód analyzuje "
            f"dotazy analýzou {ANALYZER}."
        )


# Jediné místo, které zná způsoby hledání; nový způsob je nová položka, ne větev v serveru.
SEARCH_METHODS: dict[str, Callable[[SearchResources], SearchMethod]] = {
    "vector": _vector_search,
    "fulltext": _fulltext_search,
    "hybrid": _hybrid_search,
}
DEFAULT_SEARCH_METHOD = "vector"
