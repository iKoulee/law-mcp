"""Testy vyhodnocení modelu nad korpusem a sadou dotazů. Model nahrazuje `TopicEncoder`."""

from __future__ import annotations

from itertools import count
from pathlib import Path

import pytest

from chunk_table import ChunkTable
from conftest import TOPIC_PROFILE, TopicEncoder, corpus_chunk, write_corpus
from embedding import EmbeddingModel, PrefixingEmbedder
from evaluation import Benchmark, UnknownUnitError, evaluate, evaluate_index
from evaluation_corpus import read_corpus
from evaluation_metrics import RANKING_DEPTH
from evaluation_queries import Query, QueryCategory, QuerySet
from evaluation_ranking import SearchMethod
from fulltext_analysis import ANALYZER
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


# ---------------------------------------------------------------------------
# Vyhodnocení způsobu hledání nad databází, jak ji staví indexer
# ---------------------------------------------------------------------------


@pytest.fixture
def topic_model(encoder: TopicEncoder) -> EmbeddingModel:
    return EmbeddingModel(TOPIC_PROFILE, PrefixingEmbedder(encoder))


def test_indexed_evaluation_ranks_the_units_the_search_method_finds(
    topic_model: EmbeddingModel, tmp_path: Path
) -> None:
    evaluation = evaluate_index(
        topic_model, benchmark(tmp_path, PURCHASE_QUERY), "fulltext", tmp_path / "db"
    )

    (result,) = evaluation.results
    assert result.ranking[0].unit == unit("2079")
    assert result.metrics.recall_at_1 == 1.0


def test_indexed_evaluation_ranks_a_split_unit_once(
    topic_model: EmbeddingModel, tmp_path: Path
) -> None:
    parts = [
        corpus_chunk("2235", "Nájem bytu.", id=f"par_2235#{part}", part=part, part_count=2)
        for part in (1, 2)
    ]

    evaluation = evaluate_index(
        topic_model,
        benchmark(tmp_path, LEASE_QUERY, chunks=[*parts, PURCHASE]),
        "fulltext",
        tmp_path / "db",
    )

    assert [ranked.unit for ranked in evaluation.results[0].ranking] == [unit("2235")]


def test_indexed_evaluation_leaves_out_the_units_the_corpus_skips(
    topic_model: EmbeddingModel, tmp_path: Path
) -> None:
    directory = write_corpus(
        tmp_path / "corpus",
        [LEASE, PURCHASE],
        'max_chars = 8000\nskip = ["cz/sb/2012/89:paragraf:2079"]\n',
    )
    corpus = read_corpus(directory)
    lease_only = Benchmark(
        corpus=corpus, query_set=QuerySet(version="v1", sha256="otisk", queries=(LEASE_QUERY,))
    )

    evaluation = evaluate_index(topic_model, lease_only, "vector", tmp_path / "db")

    assert unit("2079") not in [ranked.unit for ranked in evaluation.results[0].ranking]


def test_indexed_evaluation_names_the_method_and_the_text_analysis(
    topic_model: EmbeddingModel, tmp_path: Path
) -> None:
    evaluation = evaluate_index(
        topic_model, benchmark(tmp_path, LEASE_QUERY), "fulltext", tmp_path / "db"
    )

    assert evaluation.search == SearchMethod(
        strategy="fulltext", similarity="bm25", exact=True, analyzer=ANALYZER
    )


def test_indexed_evaluation_of_vector_search_names_the_ann_index(
    topic_model: EmbeddingModel, tmp_path: Path
) -> None:
    evaluation = evaluate_index(
        topic_model, benchmark(tmp_path, LEASE_QUERY), "vector", tmp_path / "db"
    )

    assert evaluation.search == SearchMethod(
        strategy="vector", similarity="cosine", exact=False, ann_index="IvfSq"
    )


def test_indexed_evaluation_without_ann_index_is_exact(
    topic_model: EmbeddingModel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Když se ANN index postavit nepodaří, LanceDB porovná dotaz se všemi chunky."""

    def refuse(table: ChunkTable) -> None:
        raise RuntimeError("málo řádků")

    monkeypatch.setattr(ChunkTable, "build_vector_index", refuse)

    evaluation = evaluate_index(
        topic_model, benchmark(tmp_path, LEASE_QUERY), "vector", tmp_path / "db"
    )

    assert evaluation.search == SearchMethod(strategy="vector", similarity="cosine", exact=True)


def test_indexed_evaluation_names_the_chunks_the_model_truncated(tmp_path: Path) -> None:
    long_chunk = corpus_chunk("3080", "Nájem. " * 50)
    model = EmbeddingModel(TOPIC_PROFILE, PrefixingEmbedder(TopicEncoder(context_chars=100)))

    evaluation = evaluate_index(
        model,
        benchmark(tmp_path, LEASE_QUERY, chunks=[LEASE, long_chunk]),
        "hybrid",
        tmp_path / "db",
    )

    assert evaluation.truncated_chunk_ids == (long_chunk["id"],)
