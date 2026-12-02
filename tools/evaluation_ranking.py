"""Přesné hledání nad vektory v paměti.

Vyhodnocení modelů nesmí záviset na ANN indexu, proto se podobnost dotazu počítá
se všemi chunky. Hodnotí se jednotky: části téže jednotky se slučují a jednotku
zastupuje její nejpodobnější část.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from embedding import Vector
from evaluation_corpus import Document
from law_model import UnitRef


@dataclass(frozen=True)
class SearchMethod:
    """Jak se k dotazu hledají jednotky. Měření pořízená různými způsoby se nesmí zaměnit."""

    strategy: str  # co se porovnává: "vector"
    similarity: str
    exact: bool  # bez ANN indexu, dotaz se porovná se všemi chunky


EXACT_COSINE = SearchMethod(strategy="vector", similarity="cosine", exact=True)


@dataclass(frozen=True)
class RankedUnit:
    """Jednotka ve výsledku hledání: kosinová podobnost a chunk, který ji zastupuje."""

    unit: UnitRef
    score: float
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


def _unit_length(rows: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    lengths = np.linalg.norm(rows, axis=1, keepdims=True)
    normalized: npt.NDArray[np.float64] = rows / lengths
    return normalized
