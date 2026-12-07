"""Testy lehkého českého stemmeru: tvary jednoho slova mají jeden kmen."""

from __future__ import annotations

import pytest

from czech_stemmer import stem
from czech_text import fold


@pytest.mark.parametrize("word", ["smlouva", "smlouvy", "smlouvě", "smlouvou", "smlouvami"])
def test_case_forms_of_a_feminine_noun_share_a_stem(word: str) -> None:
    assert stem(word) == stem("smlouva")


@pytest.mark.parametrize("word", ["zákoník", "zákoníku", "zákoníkem", "zákoníky", "zákoníků"])
def test_case_forms_of_a_masculine_noun_share_a_stem(word: str) -> None:
    assert stem(word) == stem("zákoník")


@pytest.mark.parametrize("word", ["vlastnický", "vlastnického", "vlastnickému", "vlastnická"])
def test_forms_of_an_adjective_share_a_stem(word: str) -> None:
    assert stem(word) == stem("vlastnický")


@pytest.mark.parametrize("word", ["vlastnického", "kupujícímu", "smlouvách", "zákoníků"])
def test_word_without_diacritics_has_the_stem_of_the_word_with_them(word: str) -> None:
    assert stem(fold(word)) == fold(stem(word))


def test_consonant_alternation_in_the_stem_is_undone() -> None:
    assert stem("matce") == stem("matka")


def test_inserted_e_is_dropped() -> None:
    assert stem("domeček") == stem("domečku")


def test_short_words_keep_their_ending() -> None:
    assert [stem(word) for word in ("na", "se", "být")] == ["na", "se", "být"]


def test_number_is_left_as_it_is() -> None:
    assert stem("2079") == "2079"
