"""Testy způsobů hledání nad skutečnou LanceDB v `tmp_path` a falešným modelem."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import lancedb
import pytest

from chunk_table import ChunkTable
from conftest import FAKE_DIMENSIONS, chunk_row
from embedding import EmbeddingModel, QueryEmbedder
from fulltext_analysis import ANALYZER
from indexer import TABLE_NAME, make_schema
from law_search import (
    DEFAULT_SEARCH_METHOD,
    SEARCH_METHODS,
    FulltextSearch,
    Hit,
    HybridSearch,
    IncompatibleIndexError,
    SearchMethod,
    SearchResources,
    SearchScope,
    VectorSearch,
    reciprocal_rank_fusion,
)

DAY = date(2026, 6, 1)


@pytest.fixture
def lance_table(tmp_path: Path) -> Any:
    """Prázdná tabulka chunků s fulltextovým indexem; řádky přidané potom LanceDB prohledá i tak."""
    database = lancedb.connect(str(tmp_path / "db"))
    table = database.create_table(TABLE_NAME, schema=make_schema(FAKE_DIMENSIONS))
    ChunkTable(table).build_fulltext_index()
    return table


@pytest.fixture
def resources(lance_table: Any, model: EmbeddingModel) -> SearchResources:
    return SearchResources(table=lance_table, embedder=lambda: model.embedder, analyzer=ANALYZER)


@pytest.fixture(params=sorted(SEARCH_METHODS))
def search(request: pytest.FixtureRequest, resources: SearchResources) -> SearchMethod:
    """Každý způsob hledání; co platí pro rozsah a výstup, platí pro všechny."""
    method: SearchMethod = SEARCH_METHODS[request.param](resources)
    return method


@pytest.fixture
def vector_search(lance_table: Any, model: EmbeddingModel) -> VectorSearch:
    return VectorSearch(lance_table, lambda: model.embedder)


@pytest.fixture
def fulltext_search(lance_table: Any) -> FulltextSearch:
    return FulltextSearch(lance_table)


def hit(chunk_id: str, similarity: float | None = None) -> Hit:
    return Hit(row={"id": chunk_id}, similarity=similarity)


def test_vector_search_ranks_the_row_with_the_same_text_first(
    lance_table: Any, vector_search: SearchMethod
) -> None:
    lance_table.add([chunk_row("koupe", text="koupě"), chunk_row("najem", text="nájem")])

    hits = vector_search.search("nájem", SearchScope(day=DAY), limit=2)

    assert [hit.row["id"] for hit in hits] == ["najem", "koupe"]
    assert hits[0].similarity == pytest.approx(1.0)


def test_search_finds_only_rows_effective_on_the_day(
    lance_table: Any, search: SearchMethod
) -> None:
    lance_table.add(
        [
            chunk_row("ended", text="a", valid_from="2025-01-01", valid_to="2025-12-31"),
            chunk_row("current", text="a", valid_from="2026-01-01", valid_to="2026-06-01"),
            chunk_row("future", text="a", valid_from="2027-01-01"),
        ]
    )

    hits = search.search("a", SearchScope(day=DAY), limit=10)

    assert [hit.row["id"] for hit in hits] == ["current"]


def test_search_of_an_act_finds_only_its_rows(lance_table: Any, search: SearchMethod) -> None:
    other_act = "cz/sb/2012/l'90"
    lance_table.add([chunk_row("oz", text="a"), chunk_row("zok", text="a", act_id=other_act)])

    hits = search.search("a", SearchScope(day=DAY, act_id=other_act), limit=10)

    assert [hit.row["id"] for hit in hits] == ["zok"]


def test_search_leaves_out_superseded_versions_effective_on_the_day(
    lance_table: Any, search: SearchMethod
) -> None:
    promulgated = "cz/sb/2012/89/0000-00-00"
    lance_table.add(
        [
            chunk_row("promulgated", promulgated, text="a", valid_from="2014-01-01"),
            chunk_row("consolidated", text="a"),
        ]
    )

    scope = SearchScope(day=DAY, superseded=frozenset({promulgated}))
    hits = search.search("a", scope, limit=10)

    assert [hit.row["id"] for hit in hits] == ["consolidated"]


def test_search_gives_at_most_the_limit(lance_table: Any, search: SearchMethod) -> None:
    lance_table.add([chunk_row(str(number), text="a") for number in range(5)])

    assert len(search.search("a", SearchScope(day=DAY), limit=3)) == 3


def test_search_leaves_out_the_vector(lance_table: Any, search: SearchMethod) -> None:
    lance_table.add([chunk_row("a", text="a")])

    assert "vector" not in search.search("a", SearchScope(day=DAY), limit=1)[0].row


def test_vector_search_connects_the_model_only_when_it_searches(lance_table: Any) -> None:
    def refuse() -> QueryEmbedder:
        raise AssertionError("Model se připojil bez hledání.")

    VectorSearch(lance_table, refuse)


def test_default_search_method_is_vector_search(resources: SearchResources) -> None:
    method = SEARCH_METHODS[DEFAULT_SEARCH_METHOD](resources)

    assert isinstance(method, VectorSearch)


def test_fulltext_search_finds_inflected_words_written_without_diacritics(
    lance_table: Any, fulltext_search: FulltextSearch
) -> None:
    lance_table.add([chunk_row("koupe", text="Kupní smlouva"), chunk_row("najem", text="Nájem")])

    hits = fulltext_search.search("kupni smlouvy", SearchScope(day=DAY), limit=2)

    assert [hit.row["id"] for hit in hits] == ["koupe"]


def test_fulltext_search_ranks_the_row_with_more_query_words_first(
    lance_table: Any, fulltext_search: FulltextSearch
) -> None:
    lance_table.add(
        [chunk_row("cena", text="kupní cena"), chunk_row("smlouva", text="kupní smlouva")]
    )
    ChunkTable(lance_table).build_fulltext_index()

    hits = fulltext_search.search("kupní smlouva", SearchScope(day=DAY), limit=2)

    assert [hit.row["id"] for hit in hits] == ["smlouva", "cena"]


def test_fulltext_search_does_not_know_a_similarity(
    lance_table: Any, fulltext_search: FulltextSearch
) -> None:
    lance_table.add([chunk_row("a", text="a")])

    assert fulltext_search.search("a", SearchScope(day=DAY), limit=1)[0].similarity is None


def test_fulltext_search_for_a_query_without_words_finds_nothing(
    lance_table: Any, fulltext_search: FulltextSearch
) -> None:
    lance_table.add([chunk_row("a", text="a")])

    assert fulltext_search.search("§ ,", SearchScope(day=DAY), limit=1) == []


def test_fusion_ranks_a_row_found_by_both_methods_first() -> None:
    fused = reciprocal_rank_fusion([[hit("a"), hit("b")], [hit("c"), hit("b")]], limit=3)

    assert [found.row["id"] for found in fused] == ["b", "a", "c"]


def test_fusion_keeps_the_similarity_a_method_knows() -> None:
    fused = reciprocal_rank_fusion([[hit("a")], [hit("a", similarity=0.8)]], limit=1)

    assert fused[0].similarity == 0.8


def test_fusion_gives_at_most_the_limit() -> None:
    fused = reciprocal_rank_fusion([[hit("a"), hit("b")], [hit("c")]], limit=2)

    assert len(fused) == 2


class RecordedMethod:
    """Způsob hledání, který vrátí dané výsledky a zapamatuje si, kolik jich po něm chtěli."""

    def __init__(self, *chunk_ids: str) -> None:
        self._hits = [hit(chunk_id) for chunk_id in chunk_ids]
        self.limits: list[int] = []

    def search(self, query: str, scope: SearchScope, limit: int) -> list[Hit]:
        self.limits.append(limit)
        return self._hits[:limit]


def test_hybrid_search_fuses_the_rankings_of_both_methods() -> None:
    hybrid = HybridSearch(RecordedMethod("a", "b"), RecordedMethod("c", "b"))

    hits = hybrid.search("dotaz", SearchScope(day=DAY), limit=3)

    assert [found.row["id"] for found in hits] == ["b", "a", "c"]


def test_hybrid_search_takes_more_candidates_from_each_method_than_it_gives() -> None:
    vector, fulltext = RecordedMethod(), RecordedMethod()

    HybridSearch(vector, fulltext, candidates=50).search("dotaz", SearchScope(day=DAY), limit=5)

    assert vector.limits == fulltext.limits == [50]


@pytest.mark.parametrize("name", ["fulltext", "hybrid"])
def test_full_text_methods_refuse_an_index_built_with_another_analysis(
    lance_table: Any, model: EmbeddingModel, name: str
) -> None:
    resources = SearchResources(
        table=lance_table, embedder=lambda: model.embedder, analyzer="cs-light-0"
    )

    with pytest.raises(IncompatibleIndexError, match="cs-light-0"):
        SEARCH_METHODS[name](resources)


def test_vector_search_over_the_ann_index_gives_the_exact_similarity(
    lance_table: Any, vector_search: VectorSearch
) -> None:
    lance_table.add([chunk_row(str(number), text=f"text {number}") for number in range(300)])
    ChunkTable(lance_table).build_vector_index()

    hits = vector_search.search("text 7", SearchScope(day=DAY), limit=1)

    assert hits[0].row["id"] == "7"
    assert hits[0].similarity == pytest.approx(1.0, abs=1e-6)
