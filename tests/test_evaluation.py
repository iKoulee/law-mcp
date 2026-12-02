"""Testy vyhodnocení modelu nad korpusem a sadou dotazů. Model nahrazuje `TopicEncoder`."""

from __future__ import annotations

from itertools import count
from pathlib import Path

import pytest

from conftest import TopicEncoder, corpus_chunk, write_corpus
from embedding import PrefixingEmbedder
from evaluation import Benchmark, UnknownUnitError, evaluate
from evaluation_corpus import read_corpus
from evaluation_metrics import RANKING_DEPTH
from evaluation_queries import Query, QueryCategory, QuerySet
from evaluation_ranking import SearchMethod
from law_model import UnitKind, UnitRef

LEASE = corpus_chunk("2235", "Nájemní smlouvou se pronajímatel zavazuje přenechat byt k nájmu.")
PURCHASE = corpus_chunk("2079", "Kupní smlouvou se prodávající zavazuje, kupující zaplatí kupní.")
INHERITANCE = corpus_chunk("1475", "Dědické právo je právo na pozůstalost, dědic dědí.")


def unit(number: str) -> UnitRef:
    return UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, number)


def query(
    text: str, relevant: str, category: QueryCategory = QueryCategory.LAY, id: str = ""
) -> Query:
    return Query(
        id=id or f"dotaz-{relevant}",
        category=category,
        text=text,
        relevant=frozenset({unit(relevant)}),
    )


LEASE_QUERY = query("nájem bytu", "2235")
PURCHASE_QUERY = query("co kupující kupuje", "2079", QueryCategory.KEYWORD)


def benchmark(
    directory: Path, *queries: Query, chunks: list[dict[str, object]] | None = None
) -> Benchmark:
    corpus = read_corpus(write_corpus(directory, chunks or [LEASE, PURCHASE, INHERITANCE]))
    return Benchmark(
        corpus=corpus, query_set=QuerySet(version="v1", sha256="otisk", queries=queries)
    )


@pytest.fixture
def encoder() -> TopicEncoder:
    return TopicEncoder()


@pytest.fixture
def embedder(encoder: TopicEncoder) -> PrefixingEmbedder:
    return PrefixingEmbedder(encoder)


def test_query_result_ranks_the_units_from_the_most_similar(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY))

    (result,) = evaluation.results
    assert result.ranking[0].unit == unit("2235")


def test_query_result_scores_the_ranking_against_the_relevant_units(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    misjudged = query("nájem bytu", "1475")

    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, misjudged))

    found, missed = evaluation.results
    assert (found.metrics.recall_at_1, missed.metrics.recall_at_1) == (1.0, 0.0)


def test_documents_and_queries_are_embedded_with_the_prefixes_of_the_model(
    encoder: TopicEncoder, tmp_path: Path
) -> None:
    embedder = PrefixingEmbedder(encoder, query_prefix="dotaz: ", document_prefix="text: ")

    evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, chunks=[LEASE]))

    assert encoder.batches == [[f"text: {LEASE['embed_text']}"], ["dotaz: nájem bytu"]]


def test_ranking_keeps_only_as_many_units_as_the_deepest_metric_needs(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    many = [corpus_chunk(str(number), "Nájem.") for number in range(1, RANKING_DEPTH + 6)]

    evaluation = evaluate(embedder, benchmark(tmp_path, query("nájem", "1"), chunks=many))

    assert len(evaluation.results[0].ranking) == RANKING_DEPTH


def test_evaluation_names_the_chunks_the_model_truncated(tmp_path: Path) -> None:
    long_chunk = corpus_chunk("3080", "Nájem. " * 50)
    embedder = PrefixingEmbedder(TopicEncoder(context_chars=100))

    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, chunks=[LEASE, long_chunk]))

    assert evaluation.truncated_chunk_ids == (long_chunk["id"],)


def test_evaluation_times_the_indexing_and_every_query(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    ticks = count(start=0, step=2)

    evaluation = evaluate(
        embedder, benchmark(tmp_path, LEASE_QUERY, PURCHASE_QUERY), clock=lambda: next(ticks)
    )

    assert evaluation.index_seconds == 2
    assert [result.seconds for result in evaluation.results] == [2, 2]


def test_overall_metrics_average_all_queries(embedder: PrefixingEmbedder, tmp_path: Path) -> None:
    misjudged = query("nájem bytu", "1475")

    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, misjudged))

    assert evaluation.overall().recall_at_1 == 0.5


def test_results_are_grouped_by_the_category_of_their_query(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, PURCHASE_QUERY))

    assert {
        category: [result.query.id for result in results]
        for category, results in evaluation.by_category().items()
    } == {QueryCategory.LAY: ["dotaz-2235"], QueryCategory.KEYWORD: ["dotaz-2079"]}


def test_query_whose_relevant_unit_is_missing_in_the_corpus_stops_the_evaluation_before_embedding(
    encoder: TopicEncoder, embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    stray = query("zástavní právo", "1309")

    with pytest.raises(UnknownUnitError, match=r"dotaz-1309: cz/sb/2012/89:paragraf:1309"):
        evaluate(embedder, benchmark(tmp_path, LEASE_QUERY, stray))

    assert encoder.batches == []


def test_evaluation_names_how_the_units_were_searched(
    embedder: PrefixingEmbedder, tmp_path: Path
) -> None:
    evaluation = evaluate(embedder, benchmark(tmp_path, LEASE_QUERY))

    assert evaluation.search == SearchMethod(strategy="vector", similarity="cosine", exact=True)
