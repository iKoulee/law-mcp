"""Testy přesného hledání nad vektory v paměti: pořadí jednotek podle kosinové podobnosti."""

from __future__ import annotations

import pytest

from evaluation_corpus import Document
from evaluation_ranking import RankedUnit, UnitRanker
from law_model import UnitKind, UnitRef


def unit(number: str) -> UnitRef:
    return UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, number)


def document(number: str, part: int = 1) -> Document:
    return Document(chunk_id=f"par_{number}#{part}", unit=unit(number), text=f"§ {number}")


def test_units_are_ranked_by_the_angle_to_the_query_not_by_vector_length() -> None:
    ranker = UnitRanker(
        [document("1"), document("2")],
        [[10.0, 0.0], [1.0, 1.0]],
    )

    ranking = ranker.rank([2.0, 2.0], limit=2)

    assert [ranked.unit for ranked in ranking] == [unit("2"), unit("1")]


def test_ranked_unit_carries_its_cosine_similarity_and_chunk() -> None:
    ranker = UnitRanker([document("1")], [[3.0, 4.0]])

    (ranked,) = ranker.rank([3.0, 0.0], limit=1)

    assert ranked == RankedUnit(unit=unit("1"), score=ranked.score, chunk_id="par_1#1")
    assert ranked.score == pytest.approx(0.6)


def test_parts_of_a_unit_count_once_by_their_most_similar_part() -> None:
    ranker = UnitRanker(
        [document("1", part=1), document("2"), document("1", part=2)],
        [[1.0, 0.2], [1.0, 0.5], [1.0, 1.0]],
    )

    ranking = ranker.rank([1.0, 1.0], limit=3)

    assert [(ranked.unit, ranked.chunk_id) for ranked in ranking] == [
        (unit("1"), "par_1#2"),
        (unit("2"), "par_2#1"),
    ]


def test_limit_counts_units_not_their_parts() -> None:
    ranker = UnitRanker(
        [document("1", part=1), document("1", part=2), document("2"), document("3")],
        [[1.0, 1.0], [1.0, 0.9], [1.0, 0.5], [1.0, 0.0]],
    )

    ranking = ranker.rank([1.0, 1.0], limit=2)

    assert [ranked.unit for ranked in ranking] == [unit("1"), unit("2")]


def test_equally_similar_units_keep_the_order_of_the_corpus() -> None:
    ranker = UnitRanker([document("1"), document("2")], [[1.0, 0.0], [2.0, 0.0]])

    ranking = ranker.rank([1.0, 0.0], limit=2)

    assert [ranked.unit for ranked in ranking] == [unit("1"), unit("2")]


def test_ranker_refuses_vectors_that_do_not_match_the_documents() -> None:
    with pytest.raises(ValueError, match="2 dokumenty, 1 vektor"):
        UnitRanker([document("1"), document("2")], [[1.0, 0.0]])
