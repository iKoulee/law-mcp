"""Pořadí jednotek k dotazu: přesně nad vektory v paměti, nebo způsobem hledání serveru.

Modely se porovnávají přesným hledáním, které nezávisí na ANN indexu: podobnost
dotazu se počítá se všemi chunky. Způsoby hledání serveru (vektorový přes LanceDB,
fulltextový, hybridní) se měří nad databází, jak ji staví indexer. Hodnotí se
jednotky: části téže jednotky se slučují a jednotku zastupuje její první část
ve výsledku hledání.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from embedding import Vector
from evaluation_corpus import Document
from law_model import UnitKind, UnitRef
from law_search import Hit, SearchScope
from law_search import SearchMethod as ServerSearch


@dataclass(frozen=True)
class SearchMethod:
    """Jak se k dotazu hledají jednotky. Měření pořízená různými způsoby se nesmí zaměnit."""

    strategy: str  # způsob hledání: "vector", "fulltext", "hybrid"
    similarity: str  # podle čeho se řadí: "cosine", "bm25", "rrf"
    exact: bool  # bez ANN indexu, dotaz se porovná se všemi chunky
    analyzer: str | None = None  # analýza textu fulltextového indexu, když se podle něj hledá
    ann_index: str | None = None  # druh ANN indexu, když vektorové hledání nebylo přesné


EXACT_COSINE = SearchMethod(strategy="vector", similarity="cosine", exact=True)


@dataclass(frozen=True)
class RankedUnit:
    """Jednotka ve výsledku hledání: podobnost (když ji způsob zná) a chunk, který ji zastupuje."""

    unit: UnitRef
    score: float | None
    chunk_id: str


class UnitRanker:
    """Řadí jednotky korpusu podle kosinové podobnosti jejich chunků s dotazem."""

    method = EXACT_COSINE

    def __init__(self, documents: Sequence[Document], vectors: Sequence[Vector]) -> None:
        if len(documents) != len(vectors):
            raise ValueError(
                f"Vektory neodpovídají dokumentům: {len(documents)} dokumenty, "
                f"{len(vectors)} vektor."
            )
        self._documents = documents
        self._directions = _unit_length(np.asarray(vectors, dtype=np.float64))

    def rank(self, query: Vector, limit: int) -> list[RankedUnit]:
        """Prvních `limit` jednotek od nejpodobnější; při shodě rozhoduje pořadí v korpusu."""
        similarities = self._directions @ _unit_length(np.asarray([query], dtype=np.float64))[0]
        ranking: list[RankedUnit] = []
        seen: set[UnitRef] = set()
        for position in np.argsort(-similarities, kind="stable"):
            document = self._documents[position]
            if document.unit in seen:
                continue
            seen.add(document.unit)
            ranking.append(
                RankedUnit(
                    unit=document.unit,
                    score=float(similarities[position]),
                    chunk_id=document.chunk_id,
                )
            )
            if len(ranking) == limit:
                break
        return ranking


# Kolik chunků se chce od způsobu hledání na jednu jednotku: části rozdělené jednotky
# zaberou víc míst, a jednotek tak musí zbýt dost i po sloučení.
CHUNKS_PER_UNIT = 2


class IndexedUnitRanker:
    """Řadí jednotky podle výsledků způsobu hledání serveru ve znění účinných ke dni."""

    def __init__(self, search: ServerSearch, scope: SearchScope) -> None:
        self._search = search
        self._scope = scope

    def rank(self, query: str, limit: int) -> list[RankedUnit]:
        """Prvních `limit` jednotek v pořadí, v jakém je způsob hledání vrátil."""
        hits = self._search.search(query, self._scope, limit * CHUNKS_PER_UNIT)
        ranking: list[RankedUnit] = []
        seen: set[UnitRef] = set()
        for hit in hits:
            unit = _unit_of(hit.row)
            if unit in seen:
                continue
            seen.add(unit)
            ranking.append(_ranked(unit, hit))
            if len(ranking) == limit:
                break
        return ranking


def _unit_of(row: dict[str, Any]) -> UnitRef:
    return UnitRef(act_id=row["act_id"], unit=UnitKind(row["unit"]), number=row["number"])


def _ranked(unit: UnitRef, hit: Hit) -> RankedUnit:
    return RankedUnit(unit=unit, score=hit.similarity, chunk_id=hit.row["id"])


def _unit_length(rows: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    lengths = np.linalg.norm(rows, axis=1, keepdims=True)
    normalized: npt.NDArray[np.float64] = rows / lengths
    return normalized
