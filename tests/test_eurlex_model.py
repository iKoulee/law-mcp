"""Identita aktů EU: identifikátory z ELI, citace z českého názvu, popis aktu."""

from __future__ import annotations

import re

import pytest

from act_lookup import ActFinder
from eurlex_model import (
    CellarAct,
    CellarError,
    act_id,
    citation_from_title,
    consolidated_version_id,
    describe_act,
    official_journal_version_id,
)
from law_model import Act

EIDAS_ELI = "http://data.europa.eu/eli/reg/2014/910/oj"


def test_act_id_is_the_eli_of_the_work_without_its_start_and_oj() -> None:
    assert act_id(EIDAS_ELI) == "eu/reg/2014/910"


@pytest.mark.parametrize(
    "eli",
    [
        "http://data.europa.eu/eli/reg/2014/910/2024-10-18",
        "https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2012/89",
        "http://data.europa.eu/eli/reg/2014/910/oj/ces",
    ],
    ids=["consolidated version", "other source", "expression"],
)
def test_act_id_refuses_an_eli_that_is_not_of_an_eu_act(eli: str) -> None:
    with pytest.raises(CellarError, match=re.escape(eli)):
        act_id(eli)


def test_consolidated_version_is_identified_by_the_day_it_starts() -> None:
    assert consolidated_version_id("eu/reg/2014/910", "2024-10-18") == "eu/reg/2014/910/2024-10-18"


def test_text_of_the_official_journal_is_identified_by_oj() -> None:
    assert official_journal_version_id("eu/reg/2014/910") == "eu/reg/2014/910/oj"


# Názvy, jak je Cellar vedl 11. 12. 2026, i s nezlomitelnými mezerami.
EIDAS_TITLE = (
    "Nařízení Evropského parlamentu a\xa0Rady (EU) č.\xa0910/2014 ze dne 23.\xa0července 2014 "
    "o\xa0elektronické identifikaci a\xa0službách vytvářejících důvěru pro elektronické transakce "
    "na vnitřním trhu a\xa0o zrušení směrnice 1999/93/ES"
)
GDPR_TITLE = (
    "Nařízení Evropského parlamentu a Rady (EU) 2016/679 ze dne 27. dubna 2016 o ochraně "
    "fyzických osob v souvislosti se zpracováním osobních údajů a o volném pohybu těchto údajů "
    "a o zrušení směrnice 95/46/ES (obecné nařízení o ochraně osobních údajů) "
    "(Text s významem pro EHP)"
)
NIS2_TITLE = (
    "Směrnice Evropského parlamentu a\xa0Rady (EU) 2022/2555 ze dne 14.\xa0prosince 2022 "
    "o\xa0opatřeních k\xa0zajištění vysoké společné úrovně kybernetické bezpečnosti v\xa0Unii "
    "a\xa0o\xa0změně nařízení (EU) č.\xa0910/2014 a\xa0směrnice (EU) 2018/1972 a\xa0o\xa0zrušení "
    "směrnice (EU) 2016/1148 (směrnice NIS 2) (Text s\xa0významem pro EHP)"
)
LOA_TITLE = (
    "Prováděcí nařízení Komise (EU) 2015/1502 ze dne 8. září 2015, kterým se stanoví minimální "
    "technické specifikace a postupy pro úrovně záruky prostředků pro elektronickou identifikaci "
    "podle čl. 8 odst. 3 nařízení Evropského parlamentu a Rady (EU) č. 910/2014 o elektronické "
    "identifikaci a službách vytvářejících důvěru pro elektronické transakce na vnitřním trhu "
    "(Text s významem pro EHP)"
)
EPRIVACY_TITLE = (
    "Směrnice Evropského parlamentu a\xa0Rady 2002/58/ES ze dne 12.\xa0července\xa02002 "
    "o\xa0zpracování osobních údajů a\xa0ochraně soukromí v\xa0odvětví elektronických komunikací "
    "(Směrnice o\xa0soukromí a\xa0elektronických komunikacích)"
)


@pytest.mark.parametrize(
    ("eli", "title", "citation"),
    [
        (EIDAS_ELI, EIDAS_TITLE, "nařízení (EU) č. 910/2014"),
        ("http://data.europa.eu/eli/reg/2016/679/oj", GDPR_TITLE, "nařízení (EU) 2016/679"),
        ("http://data.europa.eu/eli/dir/2022/2555/oj", NIS2_TITLE, "směrnice (EU) 2022/2555"),
        (
            "http://data.europa.eu/eli/reg_impl/2015/1502/oj",
            LOA_TITLE,
            "prováděcí nařízení (EU) 2015/1502",
        ),
        ("http://data.europa.eu/eli/dir/2002/58/oj", EPRIVACY_TITLE, "směrnice 2002/58/ES"),
    ],
    ids=["number first", "year first", "directive", "implementing regulation", "old directive"],
)
def test_citation_is_taken_from_the_czech_title(eli: str, title: str, citation: str) -> None:
    assert citation_from_title(eli, title) == citation


def test_citation_refuses_a_kind_of_act_it_cannot_name() -> None:
    eli = "http://data.europa.eu/eli/agree_internation/2014/910/oj"

    with pytest.raises(CellarError, match="agree_internation"):
        citation_from_title(eli, EIDAS_TITLE)


def test_citation_refuses_a_title_without_the_number_of_the_act() -> None:
    other_number = "http://data.europa.eu/eli/reg/2014/911/oj"

    with pytest.raises(CellarError, match="neuvádí jeho číslo"):
        citation_from_title(other_number, EIDAS_TITLE)


def cellar_act_of(eli: str, title: str, celex: str = "32014R0910") -> CellarAct:
    return CellarAct(
        celex=celex, eli=eli, title=title, entered_into_force="2014-09-17", end_of_validity=None
    )


def test_act_is_described_by_its_eli_celex_and_czech_title() -> None:
    cellar_act = cellar_act_of(EIDAS_ELI, EIDAS_TITLE, celex="32014R0910")

    assert describe_act(cellar_act) == Act(
        act_id="eu/reg/2014/910",
        source_system="eurlex",
        source_key="32014R0910",
        source_iri=EIDAS_ELI,
        jurisdiction="eu",
        collection=None,
        year=2014,
        number="910",
        citation="nařízení (EU) č. 910/2014",
        title=(
            "Nařízení Evropského parlamentu a Rady (EU) č. 910/2014 ze dne 23. července 2014 "
            "o elektronické identifikaci a službách vytvářejících důvěru pro elektronické "
            "transakce na vnitřním trhu a o zrušení směrnice 1999/93/ES"
        ),
    )


def test_title_of_the_act_leaves_out_the_note_on_eea_relevance() -> None:
    nis2 = cellar_act_of("http://data.europa.eu/eli/dir/2022/2555/oj", NIS2_TITLE)

    assert describe_act(nis2).title.endswith("(směrnice NIS 2)")


@pytest.mark.parametrize(
    ("eli", "title", "reference"),
    [
        (EIDAS_ELI, EIDAS_TITLE, "910/2014"),
        ("http://data.europa.eu/eli/reg/2016/679/oj", GDPR_TITLE, "(EU) 2016/679"),
        ("http://data.europa.eu/eli/dir/2022/2555/oj", NIS2_TITLE, "směrnice 2022/2555"),
        ("http://data.europa.eu/eli/reg_impl/2015/1502/oj", LOA_TITLE, "2015/1502"),
        ("http://data.europa.eu/eli/dir/2002/58/oj", EPRIVACY_TITLE, "2002/58/ES"),
    ],
    ids=["number first", "year first", "directive", "implementing regulation", "old directive"],
)
def test_described_act_is_found_by_its_citation(eli: str, title: str, reference: str) -> None:
    act = describe_act(cellar_act_of(eli, title))
    finder = ActFinder([act], aliases={})

    assert finder.resolve(reference) == act
    assert finder.resolve(act.citation) == act
