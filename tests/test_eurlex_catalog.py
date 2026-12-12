"""Katalog Cellaru nad nahranými odpověďmi SPARQL."""

from __future__ import annotations

import pytest

from conftest import FakeSparqlClient
from eurlex_catalog import CellarCatalog
from eurlex_model import CellarAct, CellarError, ConsolidatedResource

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
