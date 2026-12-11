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
EIDAS_AMENDMENT = replace(
    OZ_ACT,
    act_id="eu/reg/2024/1183",
    source_system="eurlex",
    source_key="32024R1183",
    jurisdiction="eu",
    collection=None,
    year=2024,
    number="1183",
    citation="nařízení (EU) 2024/1183",
    title="Nařízení Evropského parlamentu a Rady (EU) 2024/1183, kterým se mění nařízení (EU) č. 910/2014",
)
EIDAS = replace(
    EIDAS_AMENDMENT,
    act_id="eu/reg/2014/910",
    source_key="32014R0910",
    year=2014,
    number="910",
    citation="nařízení (EU) č. 910/2014",
    title="Nařízení Evropského parlamentu a Rady (EU) č. 910/2014",
)
EPRIVACY = replace(
    EIDAS_AMENDMENT,
    act_id="eu/dir/2002/58",
    source_key="32002L0058",
    year=2002,
    number="58",
    citation="směrnice 2002/58/ES",
    title="Směrnice Evropského parlamentu a Rady 2002/58/ES",
)
OFFICIAL_GAZETTE = replace(
    OZ_ACT,
    act_id="cz/ul1/1945/n1",
    source_key="ul1/1945/n1",
    collection="ul1",
    year=1945,
    number="n1",
    citation="n1/1945 Ú. l. I",
    title="Oprava vyhlášky",
)
ACTS = [CIVIL_CODE, CORPORATIONS, TREATY_89, EIDAS_AMENDMENT, EIDAS, EPRIVACY, OFFICIAL_GAZETTE]


def finder(aliases: dict[str, list[str]] | None = None) -> ActFinder:
    return ActFinder(ACTS, aliases or {})


def test_citation_finds_the_act() -> None:
    assert finder().find("90/2012 Sb.") == [CORPORATIONS]


def test_number_and_year_find_the_act_in_every_collection() -> None:
    assert finder().find("89/2012") == [CIVIL_CODE, TREATY_89]


def test_citation_of_the_treaty_collection_finds_only_the_treaty() -> None:
    assert finder().find("89/2012 Sb. m. s.") == [TREATY_89]


def test_citation_ignores_case_and_spaces_around_the_slash() -> None:
    assert finder().find("90 / 2012 sb") == [CORPORATIONS]


def test_citation_with_an_unknown_collection_mark_finds_nothing_by_citation() -> None:
    assert finder().named("90/2012 Xy.") == []


@pytest.mark.parametrize(
    "citation",
    ["2024/1183", "(EU) 2024/1183", "nařízení (EU) 2024/1183", "Nařízení (EU) 2024/1183"],
)
def test_year_first_eu_citation_finds_the_regulation(citation: str) -> None:
    assert finder().named(citation) == [EIDAS_AMENDMENT]


@pytest.mark.parametrize("citation", ["910/2014", "(EU) č. 910/2014", "nařízení (EU) č. 910/2014"])
def test_number_first_eu_citation_finds_the_regulation(citation: str) -> None:
    assert finder().named(citation) == [EIDAS]


@pytest.mark.parametrize("citation", ["2002/58", "2002/58/ES", "směrnice 2002/58/ES"])
def test_directive_is_named_with_or_without_its_mark_after_the_slash(citation: str) -> None:
    assert finder().named(citation) == [EPRIVACY]


def test_mark_of_another_series_excludes_the_act() -> None:
    assert finder().named("910/2014 Sb.") == []
    assert finder().named("(ES) 2024/1183") == []


def test_leading_words_of_a_czech_citation_are_ignored() -> None:
    assert finder().named("zákon č. 90/2012 Sb.") == [CORPORATIONS]


@pytest.mark.parametrize("citation", ["n1/1945 Ú. l. I", "N1/1945"])
def test_official_gazette_citation_with_a_letter_before_the_number_finds_the_act(
    citation: str,
) -> None:
    assert finder().named(citation) == [OFFICIAL_GAZETTE]


def test_official_gazette_part_one_differs_from_the_gazette_without_a_part() -> None:
    assert finder().named("n1/1945 Ú. l.") == []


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
