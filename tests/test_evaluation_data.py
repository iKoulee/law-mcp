"""Testy dat pro vyhodnocení v repozitáři: sada dotazů v1 musí odpovídat korpusu v1."""

from __future__ import annotations

from collections import Counter

import pytest

from evaluate_embedding import DEFAULT_CORPUS, DEFAULT_QUERIES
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
