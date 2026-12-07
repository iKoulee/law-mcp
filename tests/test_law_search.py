"""Testy způsobů hledání nad skutečnou LanceDB v `tmp_path` a falešným modelem."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import lancedb
import pytest

from conftest import FAKE_DIMENSIONS, chunk_row
from embedding import EmbeddingModel, QueryEmbedder
from indexer import TABLE_NAME, make_schema
from law_search import (
    DEFAULT_SEARCH_METHOD,
    SEARCH_METHODS,
    SearchResources,
    SearchScope,
    VectorSearch,
)

DAY = date(2026, 6, 1)


@pytest.fixture
def lance_table(tmp_path: Path) -> Any:
    database = lancedb.connect(str(tmp_path / "db"))
    return database.create_table(TABLE_NAME, schema=make_schema(FAKE_DIMENSIONS))


@pytest.fixture
def search(lance_table: Any, model: EmbeddingModel) -> VectorSearch:
    return VectorSearch(lance_table, lambda: model.embedder)


def test_vector_search_ranks_the_row_with_the_same_text_first(
    lance_table: Any, search: VectorSearch
) -> None:
    lance_table.add([chunk_row("koupe", text="koupě"), chunk_row("najem", text="nájem")])

    hits = search.search("nájem", SearchScope(day=DAY), limit=2)

    assert [hit.row["id"] for hit in hits] == ["najem", "koupe"]
    assert hits[0].similarity == pytest.approx(1.0)


def test_search_finds_only_rows_effective_on_the_day(
    lance_table: Any, search: VectorSearch
) -> None:
    lance_table.add(
        [
            chunk_row("ended", text="a", valid_from="2025-01-01", valid_to="2025-12-31"),
            chunk_row("current", text="b", valid_from="2026-01-01", valid_to="2026-06-01"),
            chunk_row("future", text="c", valid_from="2027-01-01"),
        ]
    )

    hits = search.search("a", SearchScope(day=DAY), limit=10)

    assert [hit.row["id"] for hit in hits] == ["current"]


def test_search_of_an_act_finds_only_its_rows(lance_table: Any, search: VectorSearch) -> None:
    other_act = "cz/sb/2012/l'90"
    lance_table.add([chunk_row("oz", text="a"), chunk_row("zok", text="a", act_id=other_act)])

    hits = search.search("a", SearchScope(day=DAY, act_id=other_act), limit=10)

    assert [hit.row["id"] for hit in hits] == ["zok"]


def test_search_leaves_out_superseded_versions_effective_on_the_day(
    lance_table: Any, search: VectorSearch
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


def test_search_gives_at_most_the_limit(lance_table: Any, search: VectorSearch) -> None:
    lance_table.add([chunk_row(str(number), text=str(number)) for number in range(5)])

    assert len(search.search("1", SearchScope(day=DAY), limit=3)) == 3


def test_search_leaves_out_the_vector(lance_table: Any, search: VectorSearch) -> None:
    lance_table.add([chunk_row("a")])

    assert "vector" not in search.search("a", SearchScope(day=DAY), limit=1)[0].row


def test_vector_search_connects_the_model_only_when_it_searches(lance_table: Any) -> None:
    def refuse() -> QueryEmbedder:
        raise AssertionError("Model se připojil bez hledání.")

    VectorSearch(lance_table, refuse)


def test_default_search_method_is_vector_search(lance_table: Any, model: EmbeddingModel) -> None:
    resources = SearchResources(table=lance_table, embedder=lambda: model.embedder)

    method = SEARCH_METHODS[DEFAULT_SEARCH_METHOD](resources)

    assert isinstance(method, VectorSearch)
