"""Testy srovnávání českého textu bez ohledu na velikost písmen a diakritiku."""

from __future__ import annotations

from czech_text import contains_words, fold


def test_fold_ignores_case_diacritics_and_extra_whitespace() -> None:
    assert fold("  Občanský   ZÁKONÍK ") == "obcansky zakonik"


def test_text_contains_inflected_words_of_the_query() -> None:
    assert contains_words("Zákon občanský zákoník", "občanského zákoníku")


def test_short_words_of_the_query_must_be_whole_words_of_the_text() -> None:
    assert not contains_words("Zákon o obcích", "zákon v obcích")
