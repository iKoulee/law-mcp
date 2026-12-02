"""Dělení textů do dávek pro model, který běží v procesu.

Paměť na výpočet pozornosti roste s počtem textů v dávce a s druhou mocninou
délky nejdelšího z nich. Dávka pevné velikosti, která krátkým textům svědčí,
proto u dlouhých textů vyčerpá paměť.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from embedding import Vector

# Embeduje texty na daných pozicích a vrátí jejich vektory ve stejném pořadí.
type BatchEmbedder = Callable[[Sequence[int]], list[Vector]]


@dataclass(frozen=True)
class BatchLimits:
    """Kolik textů smí mít dávka a kolik buněk matice pozornosti (texty × délka²)."""

    max_texts: int
    attention_budget: int


# Rozpočet odpovídá jednomu textu o 4 096 tokenech; matice pozornosti modelu
# se 16 hlavami pak zabere kolem 1 GB.
DEFAULT_LIMITS = BatchLimits(max_texts=32, attention_budget=4096 * 4096)


def embed_in_batches(
    token_counts: Sequence[int], embed_batch: BatchEmbedder, limits: BatchLimits
) -> list[Vector]:
    """Embeduje texty po dávkách podle délky a vrátí vektory v pořadí vstupu."""
    vectors: dict[int, Vector] = {}
    for batch in plan_batches(token_counts, limits):
        vectors.update(zip(batch, embed_batch(batch), strict=True))
    return [vectors[position] for position in range(len(token_counts))]


def plan_batches(token_counts: Sequence[int], limits: BatchLimits) -> list[list[int]]:
    """Pozice textů rozdělené do dávek, od nejdelších textů.

    Texty podobné délky se sejdou v jedné dávce, takže se málo doplňuje výplní.
    Text, který rozpočet překročí sám, dostane vlastní dávku.
    """
    longest_first = sorted(
        range(len(token_counts)), key=lambda position: token_counts[position], reverse=True
    )
    batches: list[list[int]] = []
    for position in longest_first:
        if not batches or not _has_room(batches[-1], token_counts, limits):
            batches.append([])
        batches[-1].append(position)
    return batches


def _has_room(batch: Sequence[int], token_counts: Sequence[int], limits: BatchLimits) -> bool:
    """Vejde se do dávky další text? Nejdelší je první, výplň se řídí jím."""
    longest = token_counts[batch[0]]
    return (
        len(batch) < limits.max_texts
        and (len(batch) + 1) * longest * longest <= limits.attention_budget
    )
