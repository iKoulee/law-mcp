"""Testy dat pro vyhodnocení v repozitáři: dotazy v1 odpovídají korpusu v1 a uložená měření jim."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pytest

from evaluate_embedding import DEFAULT_CORPUS, DEFAULT_QUERIES, DEFAULT_RESULTS
from evaluation_corpus import Corpus, read_corpus
from evaluation_queries import QueryCategory, QuerySet, read_query_set

# Pod tolik dotazů je průměr metrik jedné kategorie příliš hrubý, než aby se podle něj rozhodovalo.
MINIMUM_QUERIES_PER_CATEGORY = 10


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return read_corpus(DEFAULT_CORPUS)


@pytest.fixture(scope="module")
def query_set() -> QuerySet:
    return read_query_set(DEFAULT_QUERIES)


def stored_records() -> list[tuple[str, dict[str, Any]]]:
    return [
        (str(path.relative_to(DEFAULT_RESULTS)), json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(DEFAULT_RESULTS.rglob("*.json"))
    ]


def test_every_query_expects_only_units_the_corpus_holds(
    corpus: Corpus, query_set: QuerySet
) -> None:
    known = corpus.units()

    stray = {query.id: sorted(map(str, query.relevant - known)) for query in query_set.queries}

    assert {query_id: units for query_id, units in stray.items() if units} == {}


def test_every_category_has_enough_queries_to_average(query_set: QuerySet) -> None:
    counts = Counter(query.category for query in query_set.queries)

    assert all(counts[category] >= MINIMUM_QUERIES_PER_CATEGORY for category in QueryCategory)


def test_corpus_and_query_set_carry_the_version_of_their_location(
    corpus: Corpus, query_set: QuerySet
) -> None:
    assert corpus.version == DEFAULT_CORPUS.name
    assert query_set.version == DEFAULT_QUERIES.stem


def test_query_set_was_not_edited_since_a_measurement_was_stored(query_set: QuerySet) -> None:
    measured_on_another_text = [
        name
        for name, record in stored_records()
        if record["queries"]["version"] == query_set.version
        and record["queries"]["sha256"] != query_set.sha256
    ]

    assert measured_on_another_text == []


def test_corpus_was_not_edited_since_a_measurement_was_stored(corpus: Corpus) -> None:
    current = {(file.name, file.sha256) for file in corpus.files}

    measured_on_other_files = [
        name
        for name, record in stored_records()
        if record["corpus"]["version"] == corpus.version
        and {(file["name"], file["sha256"]) for file in record["corpus"]["files"]} != current
    ]

    assert measured_on_other_files == []
