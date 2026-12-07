"""Testy analýzy textu pro fulltextový index: text i dotaz dají stejné termy."""

from __future__ import annotations

from fulltext_analysis import search_terms


def test_inflected_query_without_diacritics_gives_the_terms_of_the_text() -> None:
    assert search_terms("kupni smlouvy") == search_terms("Kupní smlouva")


def test_numbers_are_terms_and_punctuation_is_not() -> None:
    assert search_terms("§ 2079 odst. 1") == search_terms("2079 odst 1")
