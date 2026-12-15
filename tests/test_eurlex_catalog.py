"""Katalog Cellaru nad nahranými odpověďmi SPARQL."""

from __future__ import annotations

import pytest

from conftest import FakeSparqlClient
from eurlex_catalog import CellarCatalog
from eurlex_model import (
    CellarAct,
    CellarApplicationDay,
    CellarCorrection,
    CellarError,
    ConsolidatedResource,
)
from law_model import ApplicationKind

CONSOLIDATED_QUERY = "cdm:act_consolidated_date"


def test_consolidated_versions_of_eidas_in_date_order(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_recording(CONSOLIDATED_QUERY, "cellar_eidas_consolidated.json")

    versions = CellarCatalog(sparql_client).consolidated_versions("32014R0910")

    assert [(version.celex, version.valid_from) for version in versions] == [
        ("02014R0910-20140917", "2014-09-17"),
        ("02014R0910-20240520", "2024-05-20"),
        ("02014R0910-20241018", "2024-10-18"),
    ]


def test_consolidated_version_names_the_resources_it_consolidates(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_recording(CONSOLIDATED_QUERY, "cellar_eidas_consolidated.json")

    versions = CellarCatalog(sparql_client).consolidated_versions("32014R0910")

    assert set(versions[1].consolidates) == {
        ConsolidatedResource("32014R0910", "http://data.europa.eu/eli/reg/2014/910/oj"),
        ConsolidatedResource("32024R1183", "http://data.europa.eu/eli/reg/2024/1183/oj"),
    }


def test_consolidated_version_without_listed_resources_consolidates_nothing(
    sparql_client: FakeSparqlClient,
) -> None:
    row = {"version_celex": "02016R0679-20160504", "valid_from": "2016-05-04"}
    sparql_client.respond_with_rows(CONSOLIDATED_QUERY, [row])

    (version,) = CellarCatalog(sparql_client).consolidated_versions("32016R0679")

    assert version.consolidates == ()


def test_consolidated_versions_are_asked_for_by_the_exact_celex(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_recording(CONSOLIDATED_QUERY, "cellar_nis2_consolidated.json")

    CellarCatalog(sparql_client).consolidated_versions("32022L2555")

    (query,) = sparql_client.queries
    assert '"32022L2555"^^xsd:string' in query


ACTS_QUERY = "cdm:expression_title"
EIDAS_TITLE = (
    "Nařízení Evropského parlamentu a\xa0Rady (EU) č.\xa0910/2014 ze dne 23.\xa0července 2014 "
    "o\xa0elektronické identifikaci a\xa0službách vytvářejících důvěru pro elektronické transakce "
    "na vnitřním trhu a\xa0o zrušení směrnice 1999/93/ES"
)


def test_acts_are_described_in_the_order_asked_for(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_recording(ACTS_QUERY, "cellar_acts.json")

    acts = CellarCatalog(sparql_client).acts(["32024R1183", "32014R0910"])

    assert [act.celex for act in acts] == ["32024R1183", "32014R0910"]
    assert acts[1] == CellarAct(
        celex="32014R0910",
        eli="http://data.europa.eu/eli/reg/2014/910/oj",
        title=EIDAS_TITLE,
        entered_into_force="2014-09-17",
        end_of_validity=None,
    )


def test_acts_refuse_a_celex_cellar_does_not_know(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_recording(ACTS_QUERY, "cellar_acts.json")

    with pytest.raises(CellarError, match="32099R9999"):
        CellarCatalog(sparql_client).acts(["32014R0910", "32099R9999"])


def test_entry_into_force_before_the_date_of_the_document_is_left_out(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_recording(ACTS_QUERY, "cellar_acts.json")

    [dsa] = CellarCatalog(sparql_client).acts(["32022R2065"])

    # Cellar vede u DSA i 2022-02-17, dřív než datum dokumentu 2022-10-19.
    assert dsa.entered_into_force == "2022-11-16"


EIDAS_ROW = {
    "celex": "32014R0910",
    "eli": "http://data.europa.eu/eli/reg/2014/910/oj",
    "title": EIDAS_TITLE,
    "entry_into_force": "2014-09-17",
    "end_of_validity": "9999-12-31",
}


@pytest.mark.parametrize(
    ("missing", "message"),
    [("eli", "ELI"), ("title", "český název"), ("entry_into_force", "vstupu v platnost")],
)
def test_acts_refuse_an_act_without_what_the_database_needs(
    sparql_client: FakeSparqlClient, missing: str, message: str
) -> None:
    row = {name: value for name, value in EIDAS_ROW.items() if name != missing}
    sparql_client.respond_with_rows(ACTS_QUERY, [row])

    with pytest.raises(CellarError, match=f"32014R0910.*{message}"):
        CellarCatalog(sparql_client).acts(["32014R0910"])


def test_acts_refuse_an_act_entering_into_force_only_before_its_document(
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_rows(ACTS_QUERY, [EIDAS_ROW | {"document_date": "2015-01-01"}])

    with pytest.raises(CellarError, match=r"32014R0910.*vstupu v platnost.*2015-01-01"):
        CellarCatalog(sparql_client).acts(["32014R0910"])


def test_catalog_refuses_a_celex_that_would_break_the_query(
    sparql_client: FakeSparqlClient,
) -> None:
    with pytest.raises(CellarError, match="není číslo CELEX"):
        CellarCatalog(sparql_client).consolidated_versions('32014R0910" } #')

    assert sparql_client.queries == []


LISTED_ACTS = ["32014R0910", "32015R1502", "32016R0679", "32022R2065", "32022L2555", "32024R1689"]
APPLICATION_QUERY = "annotation:type_of_date"
AI_ACT = "32024R1689"


def application_days_of(sparql_client: FakeSparqlClient, celex: str) -> list[CellarApplicationDay]:
    sparql_client.respond_with_recording(APPLICATION_QUERY, "cellar_application_days.json")
    days = CellarCatalog(sparql_client).application_days(LISTED_ACTS)
    return [day for day in days if day.act_celex == celex]


def test_application_days_of_the_ai_act_name_the_article_setting_them(
    sparql_client: FakeSparqlClient,
) -> None:
    days = application_days_of(sparql_client, AI_ACT)

    assert days == [
        CellarApplicationDay(AI_ACT, "2025-02-02", ApplicationKind.PART, "čl. 113 písm. a)"),
        CellarApplicationDay(AI_ACT, "2025-08-02", ApplicationKind.PART, "čl. 113 písm. b)"),
        CellarApplicationDay(AI_ACT, "2026-08-02", ApplicationKind.ACT, "čl. 113"),
        CellarApplicationDay(AI_ACT, "2027-08-02", ApplicationKind.PART, "čl. 113 písm. c)"),
    ]


def test_application_day_names_the_paragraph_of_the_article(
    sparql_client: FakeSparqlClient,
) -> None:
    days = application_days_of(sparql_client, "32014R0910")

    assert [(day.day, day.provision) for day in days] == [
        ("2014-09-17", "čl. 52 odst. 2"),
        ("2016-07-01", "čl. 52 odst. 2"),
    ]


def test_application_day_before_the_date_of_the_document_is_left_out(
    sparql_client: FakeSparqlClient,
) -> None:
    days = application_days_of(sparql_client, "32022R2065")

    # Cellar vede u DSA použitelnost od 2022-02-17 místo 2024-02-17, dřív než datum dokumentu.
    assert [(day.day, day.kind) for day in days] == [("2022-11-16", ApplicationKind.PART)]


def test_transposition_days_of_a_directive_are_its_application_days(
    sparql_client: FakeSparqlClient,
) -> None:
    days = application_days_of(sparql_client, "32022L2555")

    assert days == [
        CellarApplicationDay(
            "32022L2555", "2024-10-17", ApplicationKind.TRANSPOSITION_ADOPTION, "čl. 41 odst. 1"
        ),
        CellarApplicationDay(
            "32022L2555", "2024-10-18", ApplicationKind.TRANSPOSITION_APPLICATION, "čl. 41 odst. 1"
        ),
    ]


def test_act_applicable_from_its_entry_into_force_has_no_application_day(
    sparql_client: FakeSparqlClient,
) -> None:
    assert application_days_of(sparql_client, "32015R1502") == []


def test_application_day_without_an_article_has_no_provision(
    sparql_client: FakeSparqlClient,
) -> None:
    row = {
        "celex": AI_ACT,
        "property": ENTRY_INTO_FORCE,
        "day": "2026-08-02",
        "type": "{MA|http://publications.europa.eu/resource/authority/fd_335/MA}",
        "comment": "{V|http://publications.europa.eu/resource/authority/fd_335/V}",
    }
    sparql_client.respond_with_rows(APPLICATION_QUERY, [row])

    [day] = CellarCatalog(sparql_client).application_days([AI_ACT])

    assert day.provision == ""


ENTRY_INTO_FORCE = "http://publications.europa.eu/ontology/cdm#resource_legal_date_entry-into-force"
CORRECTION_QUERY = "cdm:resource_legal_corrects_resource_legal"


def test_corrections_are_those_with_a_czech_text(sparql_client: FakeSparqlClient) -> None:
    sparql_client.respond_with_recording(CORRECTION_QUERY, "cellar_corrections.json")

    corrections = CellarCatalog(sparql_client).corrections(LISTED_ACTS)

    assert [(c.act_celex, c.celex, c.published_on) for c in corrections] == [
        ("32014R0910", "32014R0910R(01)", "2014-11-12"),
        ("32016R0679", "32016R0679R(02)", "2018-05-23"),
        ("32016R0679", "32016R0679R(03)", "2021-03-04"),
        ("32024R1689", "32024R1689R(03)", "2026-03-27"),
    ]
    assert corrections[-1].eli == (
        "http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj"
    )
    assert "language/CES" in sparql_client.queries[0]


def test_correction_without_an_eli_is_named_by_its_cellar_document(
    sparql_client: FakeSparqlClient,
) -> None:
    row = {"celex": AI_ACT, "correction_celex": "32024R1689R(03)", "document_date": "2026-03-27"}
    sparql_client.respond_with_rows(CORRECTION_QUERY, [row])

    [correction] = CellarCatalog(sparql_client).corrections([AI_ACT])

    assert correction == CellarCorrection(
        act_celex=AI_ACT,
        celex="32024R1689R(03)",
        eli="http://publications.europa.eu/resource/celex/32024R1689R(03)",
        published_on="2026-03-27",
    )
