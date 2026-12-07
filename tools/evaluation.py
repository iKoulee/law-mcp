"""Vyhodnocení embedding modelu a způsobu hledání: jak dobře najdou známé správné jednotky.

`evaluate` měří model: embeduje celý korpus a každý dotaz, hledá přesně nad vektory
v paměti a pořadí jednotek porovná se správnými odpověďmi dotazu. Všichni kandidáti
se tak měří nad stejnými chunky, stejnými dotazy a bez vlivu ANN indexu.

`evaluate_index` měří způsob hledání serveru: korpus zaindexuje indexerem do databáze
(i s fulltextovým a ANN indexem) a dotazy položí způsobem z `SEARCH_METHODS`, takže
se měří přesně to, co server dělá.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import lancedb

from chunk_table import ChunkTable
from embedding import DocumentEmbedder, EmbeddingModel, QueryEmbedder
from evaluation_corpus import Corpus
from evaluation_metrics import RANKING_DEPTH, Metrics, mean_metrics, score_ranking
from evaluation_queries import Query, QueryCategory, QuerySet
from evaluation_ranking import IndexedUnitRanker, RankedUnit, SearchMethod, UnitRanker
from fulltext_analysis import ANALYZER
from indexer import TABLE_NAME, embed_batch, index
from law_search import SEARCH_METHODS, SearchResources, SearchScope

type Clock = Callable[[], float]

# Podle čeho způsoby hledání serveru řadí a které z nich hledají ve fulltextovém indexu
_SIMILARITY = {"vector": "cosine", "fulltext": "bm25", "hybrid": "rrf"}
_USES_VECTORS = frozenset({"vector", "hybrid"})
_USES_FULLTEXT = frozenset({"fulltext", "hybrid"})


class UnknownUnitError(ValueError):
    """Dotaz čeká jednotku, kterou korpus neobsahuje; žádný model by ji nenašel."""


class Embedder(DocumentEmbedder, QueryEmbedder, Protocol):
    """Vyhodnocení embeduje dokumenty i dotazy, vždy stejným modelem."""


class Ranker(Protocol):
    """Prvních `limit` jednotek korpusu k dotazu."""

    def rank(self, query: str, limit: int) -> list[RankedUnit]: ...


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
        results=_answers(query_set, _ExactRanker(embedder, ranker), clock),
    )


def evaluate_index(
    model: EmbeddingModel,
    benchmark: Benchmark,
    search: str,
    database: Path,
    clock: Clock = time.perf_counter,
) -> Evaluation:
    """Změří způsob hledání `search` z `SEARCH_METHODS` nad korpusem zaindexovaným do `database`.

    Databáze se postaví znovu. Hledá se ve zněních účinných ke dni stažení korpusu.
    """
    corpus, query_set = benchmark.corpus, benchmark.query_set
    _require_known_units(query_set, corpus)

    started = clock()
    summary = index(
        list(corpus.paths), database, model, recreate=True, skip_units=set(corpus.skipped)
    )
    index_seconds = clock() - started

    table = lancedb.connect(str(database)).open_table(TABLE_NAME)
    resources = SearchResources(table=table, embedder=lambda: model.embedder, analyzer=ANALYZER)
    ranker = IndexedUnitRanker(
        SEARCH_METHODS[search](resources), SearchScope(day=corpus.retrieved_on)
    )
    return Evaluation(
        search=_indexed_method(search, ChunkTable(table).vector_index_type()),
        truncated_chunk_ids=tuple(summary.truncated),
        index_seconds=index_seconds,
        results=_answers(query_set, ranker, clock),
    )


def _indexed_method(search: str, ann_index: str | None) -> SearchMethod:
    """Popis způsobu hledání serveru pro záznam měření."""
    ann_index = ann_index if search in _USES_VECTORS else None
    return SearchMethod(
        strategy=search,
        similarity=_SIMILARITY[search],
        exact=ann_index is None,
        analyzer=ANALYZER if search in _USES_FULLTEXT else None,
        ann_index=ann_index,
    )


class _ExactRanker:
    """Přesné hledání: dotaz embeduje model a jednotky řadí podobnost v paměti."""

    def __init__(self, embedder: QueryEmbedder, ranker: UnitRanker) -> None:
        self._embedder = embedder
        self._ranker = ranker

    def rank(self, query: str, limit: int) -> list[RankedUnit]:
        return self._ranker.rank(self._embedder.embed_query(query), limit)


def _answers(query_set: QuerySet, ranker: Ranker, clock: Clock) -> tuple[QueryResult, ...]:
    return tuple(_answer(query, ranker, clock) for query in query_set.queries)


def _answer(query: Query, ranker: Ranker, clock: Clock) -> QueryResult:
    started = clock()
    ranking = ranker.rank(query.text, limit=RANKING_DEPTH)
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
