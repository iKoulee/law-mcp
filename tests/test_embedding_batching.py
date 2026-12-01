"""Testy dělení textů do dávek podle délky v tokenech."""

from __future__ import annotations

from embedding_batching import BatchLimits, plan_batches

LIMITS = BatchLimits(max_texts=4, attention_budget=100 * 100)


def test_short_texts_share_one_batch() -> None:
    assert plan_batches([10, 10, 10], LIMITS) == [[0, 1, 2]]


def test_no_text_makes_no_batch() -> None:
    assert plan_batches([], LIMITS) == []


def test_batch_holds_at_most_the_allowed_number_of_texts() -> None:
    assert plan_batches([10] * 6, LIMITS) == [[0, 1, 2, 3], [4, 5]]


def test_texts_are_batched_from_the_longest_so_that_similar_lengths_meet() -> None:
    assert plan_batches([10, 40, 10, 40, 10, 40, 10, 40], LIMITS) == [[1, 3, 5, 7], [0, 2, 4, 6]]


def test_long_texts_get_a_batch_within_the_attention_budget() -> None:
    # Dva texty po 60 tokenech dají 2 x 60² = 7 200 buněk, třetí by rozpočet 10 000 překročil.
    assert plan_batches([60, 60, 60], LIMITS) == [[0, 1], [2]]


def test_text_over_the_budget_on_its_own_gets_its_own_batch() -> None:
    assert plan_batches([500, 10, 10], LIMITS) == [[0], [1, 2]]
