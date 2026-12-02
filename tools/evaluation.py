"""Vyhodnocení embedding modelu: jak dobře najde známé správné jednotky.

Model embeduje celý korpus a každý dotaz, hledá se přesně nad vektory v paměti
a pořadí jednotek se porovná se správnými odpověďmi dotazu. Všichni kandidáti
se tak měří nad stejnými chunky, stejnými dotazy a bez vlivu ANN indexu.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from embedding import DocumentEmbedder, QueryEmbedder
from evaluation_corpus import Corpus
from evaluation_metrics import RANKING_DEPTH, Metrics, mean_metrics, score_ranking
from evaluation_queries import Query, QueryCategory, QuerySet
from evaluation_ranking import RankedUnit, SearchMethod, UnitRanker
from indexer import embed_batch

type Clock = Callable[[], float]


class UnknownUnitError(ValueError):
    """Dotaz čeká jednotku, kterou korpus neobsahuje; žádný model by ji nenašel."""


class Embedder(DocumentEmbedder, QueryEmbedder, Protocol):
    """Vyhodnocení embeduje dokumenty i dotazy, vždy stejným modelem."""


@dataclass(frozen=True)
class Benchmark:
    """Nad čím se měří: korpus a dotazy se správnými odpověďmi."""

    corpus: Corpus
    query_set: QuerySet


@dataclass(frozen=True)
class QueryResult:
    """Co model na dotaz našel, jak to odpovídá správným jednotkám a jak dlouho to trvalo."""

    query: Query
    ranking: tuple[RankedUnit, ...]
    metrics: Metrics
    seconds: float


@dataclass(frozen=True)
class Evaluation:
    search: SearchMethod
    truncated_chunk_ids: tuple[str, ...]
    index_seconds: float
    results: tuple[QueryResult, ...]

    def overall(self) -> Metrics:
        return mean_of(self.results)

    def by_category(self) -> dict[QueryCategory, tuple[QueryResult, ...]]:
        """Výsledky po kategoriích dotazu, v pořadí, v jakém se kategorie v sadě objevují."""
        grouped: dict[QueryCategory, list[QueryResult]] = {}
        for result in self.results:
            grouped.setdefault(result.query.category, []).append(result)
        return {category: tuple(results) for category, results in grouped.items()}


def mean_of(results: Sequence[QueryResult]) -> Metrics:
    return mean_metrics([result.metrics for result in results])


def evaluate(
    embedder: Embedder, benchmark: Benchmark, clock: Clock = time.perf_counter
) -> Evaluation:
    corpus, query_set = benchmark.corpus, benchmark.query_set
    _require_known_units(query_set, corpus)

    started = clock()
    encoding = embed_batch(embedder, [document.text for document in corpus.documents])
    index_seconds = clock() - started

    ranker = UnitRanker(corpus.documents, encoding.vectors)
    return Evaluation(
        search=ranker.method,
        truncated_chunk_ids=tuple(
            corpus.documents[position].chunk_id for position in sorted(encoding.truncated)
        ),
        index_seconds=index_seconds,
        results=tuple(_answer(query, embedder, ranker, clock) for query in query_set.queries),
    )


def _answer(query: Query, embedder: QueryEmbedder, ranker: UnitRanker, clock: Clock) -> QueryResult:
    started = clock()
    ranking = ranker.rank(embedder.embed_query(query.text), limit=RANKING_DEPTH)
    seconds = clock() - started
    return QueryResult(
        query=query,
        ranking=tuple(ranking),
        metrics=score_ranking([ranked.unit for ranked in ranking], query.relevant),
        seconds=seconds,
    )


def _require_known_units(query_set: QuerySet, corpus: Corpus) -> None:
    known = corpus.units()
    unknown = [
        f"{query.id}: {unit}"
        for query in query_set.queries
        for unit in sorted(query.relevant - known, key=str)
    ]
    if unknown:
        raise UnknownUnitError(
            "Správné jednotky těchto dotazů v korpusu nejsou:\n  " + "\n  ".join(unknown)
        )
