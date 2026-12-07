"""Testy dohledání aktu podle citace, identifikátoru, aliasu a slov z názvu."""

from __future__ import annotations

from dataclasses import replace

import pytest

from act_lookup import ActFinder, AmbiguousActError, UnknownActError
from conftest import OZ_ACT

CIVIL_CODE = OZ_ACT
CORPORATIONS = replace(
    OZ_ACT,
    act_id="cz/sb/2012/90",
    source_key="sb/2012/90",
    number="90",
    citation="90/2012 Sb.",
    title="Zákon o obchodních společnostech a družstvech (zákon o obchodních korporacích)",
)
TREATY_89 = replace(
    OZ_ACT,
    act_id="cz/sm/2012/89",
    source_key="sm/2012/89",
    collection="sm",
    citation="89/2012 Sb. m. s.",
    title="Sdělení Ministerstva zahraničních věcí o sjednání Dohody",
)
ACTS = [CIVIL_CODE, CORPORATIONS, TREATY_89]


def finder(aliases: dict[str, list[str]] | None = None) -> ActFinder:
    return ActFinder(ACTS, aliases or {})


def test_citation_finds_the_act() -> None:
    assert finder().find("90/2012 Sb.") == [CORPORATIONS]


def test_number_and_year_find_the_act_in_every_collection() -> None:
    assert finder().find("89/2012") == [CIVIL_CODE, TREATY_89]


def test_citation_of_the_treaty_collection_finds_only_the_treaty() -> None:
    assert finder().find("89/2012 Sb. m. s.") == [TREATY_89]


def test_identifier_and_source_key_find_the_act() -> None:
    assert finder().find("cz/sb/2012/90") == [CORPORATIONS]
    assert finder().find("sb/2012/90") == [CORPORATIONS]


def test_alias_finds_the_act_regardless_of_case_and_diacritics() -> None:
    aliases = {CORPORATIONS.act_id: ["ZOK"], CIVIL_CODE.act_id: ["občanský zákoník"]}

    assert finder(aliases).find("zok") == [CORPORATIONS]
    assert finder(aliases).find("Obcansky zakonik") == [CIVIL_CODE]


def test_inflected_words_of_the_title_find_the_act() -> None:
    assert finder().find("občanského zákoníku") == [CIVIL_CODE]


def test_title_search_needs_every_word_of_the_query() -> None:
    assert finder().find("občanský zákoník o korporacích") == []


def test_short_words_of_the_query_must_match_whole_words_of_the_title() -> None:
    assert finder().find("zákon o obchodních korporacích") == [CORPORATIONS]
    assert finder().find("zákon v obchodních korporacích") == []


def test_words_of_an_alias_find_the_act_like_words_of_the_title() -> None:
    aliases = {CORPORATIONS.act_id: ["korporátní zákon"]}

    assert finder(aliases).find("korporátního") == [CORPORATIONS]


def test_shorter_titles_come_first() -> None:
    assert finder().find("zákon") == [CIVIL_CODE, CORPORATIONS]


def test_exact_matches_come_before_matches_of_the_title() -> None:
    aliases = {CORPORATIONS.act_id: ["zákoník"]}

    assert finder(aliases).find("zákoník") == [CORPORATIONS, CIVIL_CODE]


def test_resolve_gives_the_single_act_a_citation_names() -> None:
    assert finder().resolve("89/2012 Sb.") == CIVIL_CODE


def test_resolve_refuses_a_reference_that_names_several_acts() -> None:
    with pytest.raises(AmbiguousActError) as error:
        finder().resolve("89/2012")

    assert error.value.candidates == [CIVIL_CODE, TREATY_89]


def test_resolve_does_not_guess_from_words_of_the_title_and_suggests_them() -> None:
    with pytest.raises(UnknownActError) as error:
        finder().resolve("obchodních korporacích")

    assert error.value.suggestions == [CORPORATIONS]


def test_resolve_refuses_an_act_the_database_does_not_have() -> None:
    with pytest.raises(UnknownActError, match=r"„1/2099 Sb\.“"):
        finder().resolve("1/2099 Sb.")


def test_named_gives_only_acts_named_exactly_and_never_by_words_of_the_title() -> None:
    assert finder().named("89/2012") == [CIVIL_CODE, TREATY_89]
    assert finder().named("obchodních korporacích") == []
