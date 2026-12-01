"""Metriky kvality vyhledávání nad pořadím jednotek: recall, MRR a nDCG.

Relevance je binární: jednotka buď mezi správné odpovědi dotazu patří, nebo ne.
Pořadí je seznam jednotek od nejpodobnější, každá jednotka v něm je nejvýš jednou.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields
from math import log2

from law_model import UnitRef

# Nejhlubší místo pořadí, na které se některá metrika dívá.
RANKING_DEPTH = 20


@dataclass(frozen=True)
class Metrics:
    """Metriky jednoho dotazu, nebo jejich průměr přes více dotazů."""

    ndcg_at_10: float
    recall_at_1: float
    recall_at_5: float
    recall_at_10: float
    recall_at_20: float
    mrr_at_10: float


def recall_at(ranking: Sequence[UnitRef], relevant: frozenset[UnitRef], cutoff: int) -> float:
    """Podíl správných jednotek, které jsou mezi prvními `cutoff` výsledky."""
    found = relevant.intersection(ranking[:cutoff])
    return len(found) / len(relevant)


def reciprocal_rank_at(
    ranking: Sequence[UnitRef], relevant: frozenset[UnitRef], cutoff: int
) -> float:
    """Převrácená hodnota pozice první správné jednotky; nula, když mezi prvními `cutoff` není."""
    for position, unit in enumerate(ranking[:cutoff], start=1):
        if unit in relevant:
            return 1 / position
    return 0.0


def ndcg_at(ranking: Sequence[UnitRef], relevant: frozenset[UnitRef], cutoff: int) -> float:
    """Zisk správných jednotek zlevněný logaritmem pozice, vztažený k nejlepšímu možnému pořadí."""
    gain = sum(
        _discount(position)
        for position, unit in enumerate(ranking[:cutoff], start=1)
        if unit in relevant
    )
    best_possible = sum(
        _discount(position) for position in range(1, min(len(relevant), cutoff) + 1)
    )
    return gain / best_possible


def _discount(position: int) -> float:
    return 1 / log2(position + 1)


def score_ranking(ranking: Sequence[UnitRef], relevant: frozenset[UnitRef]) -> Metrics:
    """Všechny metriky jednoho dotazu."""
    return Metrics(
        ndcg_at_10=ndcg_at(ranking, relevant, 10),
        recall_at_1=recall_at(ranking, relevant, 1),
        recall_at_5=recall_at(ranking, relevant, 5),
        recall_at_10=recall_at(ranking, relevant, 10),
        recall_at_20=recall_at(ranking, relevant, RANKING_DEPTH),
        mrr_at_10=reciprocal_rank_at(ranking, relevant, 10),
    )


def mean_metrics(scores: Sequence[Metrics]) -> Metrics:
    """Průměr každé metriky přes dotazy."""
    if not scores:
        raise ValueError("Průměr metrik potřebuje aspoň jeden dotaz, nedostal žádný dotaz.")
    return Metrics(
        **{
            field.name: sum(getattr(score, field.name) for score in scores) / len(scores)
            for field in fields(Metrics)
        }
    )
