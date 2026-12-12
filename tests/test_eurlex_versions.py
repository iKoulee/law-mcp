"""Znění aktů EU: platnost, rozsah ke dni, katalog znění a novely."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from act_catalog import ActCatalog
from conftest import FakeSparqlClient
from eurlex_catalog import CellarCatalog
from eurlex_model import CellarAct, ConsolidatedVersion, describe_act
from eurlex_versions import (
    act_catalog,
    act_versions,
    amendments_of,
    consolidates_amendment,
    version_catalog,
    versions_in_scope,
)
from law_model import ActVersion, Amendment
from version_catalog import Validity, VersionCatalog

RETRIEVED_ON = "2026-12-11"
CONSOLIDATED_QUERY = "cdm:act_consolidated_date"
EIDAS = CellarAct(
    celex="32014R0910",
    eli="http://data.europa.eu/eli/reg/2014/910/oj",
    title="Nařízení Evropského parlamentu a Rady (EU) č. 910/2014 …",
    entered_into_force="2014-09-17",
    end_of_validity=None,
)


def consolidated(valid_from: str) -> ConsolidatedVersion:
    return ConsolidatedVersion(f"02014R0910-{valid_from.replace('-', '')}", valid_from, ())


EIDAS_VERSIONS = [
    consolidated("2014-09-17"),
    consolidated("2024-05-20"),
    consolidated("2024-10-18"),
]


def test_consolidated_version_ends_the_day_before_the_next_starts() -> None:
    versions = act_versions(EIDAS, EIDAS_VERSIONS, RETRIEVED_ON)

    assert [
        (version.version_id, version.valid_from, version.valid_to)
        for version in versions
        if not version.is_promulgated
    ] == [
        ("eu/reg/2014/910/2014-09-17", "2014-09-17", "2024-05-19"),
        ("eu/reg/2014/910/2024-05-20", "2024-05-20", "2024-10-17"),
        ("eu/reg/2014/910/2024-10-18", "2024-10-18", None),
    ]


def test_text_of_the_official_journal_is_in_force_from_the_entry_into_force_of_the_act() -> None:
    ended = replace(EIDAS, entered_into_force="2014-09-17", end_of_validity="2030-12-31")

    versions = act_versions(ended, EIDAS_VERSIONS, RETRIEVED_ON)

    assert versions[0] == ActVersion(
        version_id="eu/reg/2014/910/oj",
        act_id="eu/reg/2014/910",
        valid_from="2014-09-17",
        valid_to="2030-12-31",
        is_promulgated=True,
        source_iri="http://data.europa.eu/eli/reg/2014/910/oj",
        retrieved_on=RETRIEVED_ON,
    )


def test_consolidated_version_comes_from_its_document_in_cellar() -> None:
    versions = act_versions(EIDAS, EIDAS_VERSIONS, RETRIEVED_ON)

    assert versions[-1] == ActVersion(
        version_id="eu/reg/2014/910/2024-10-18",
        act_id="eu/reg/2014/910",
        valid_from="2024-10-18",
        valid_to=None,
        is_promulgated=False,
        source_iri="http://publications.europa.eu/resource/celex/02014R0910-20241018",
        retrieved_on=RETRIEVED_ON,
    )


def test_act_without_consolidated_versions_has_only_its_text_of_the_official_journal() -> None:
    versions = act_versions(EIDAS, [], RETRIEVED_ON)

    assert [version.version_id for version in versions] == ["eu/reg/2014/910/oj"]


def version_ids(versions: list[ActVersion]) -> list[str]:
    return [version.version_id for version in versions]


def test_scope_is_the_version_in_force_on_the_day_and_every_later_one() -> None:
    versions = act_versions(EIDAS, EIDAS_VERSIONS, RETRIEVED_ON)

    in_scope = versions_in_scope(versions, date(2024, 6, 1))

    assert version_ids(in_scope) == ["eu/reg/2014/910/2024-05-20", "eu/reg/2014/910/2024-10-18"]


def test_scope_of_an_act_without_consolidated_versions_is_its_text_of_the_official_journal() -> (
    None
):
    versions = act_versions(EIDAS, [], RETRIEVED_ON)

    assert version_ids(versions_in_scope(versions, date(2026, 12, 11))) == ["eu/reg/2014/910/oj"]


def test_scope_before_the_first_consolidated_version_starts_with_the_official_journal() -> None:
    versions = act_versions(EIDAS, EIDAS_VERSIONS[-1:], RETRIEVED_ON)

    in_scope = versions_in_scope(versions, date(2024, 9, 1))

    assert version_ids(in_scope) == ["eu/reg/2014/910/oj", "eu/reg/2014/910/2024-10-18"]


def test_scope_of_an_act_no_longer_in_force_is_empty() -> None:
    ended = replace(EIDAS, end_of_validity="2025-12-31")
    versions = act_versions(ended, EIDAS_VERSIONS, RETRIEVED_ON)

    assert versions_in_scope(versions, date(2026, 12, 11)) == []


def test_version_catalog_lists_every_version_of_the_source_with_its_validity() -> None:
    versions = act_versions(EIDAS, EIDAS_VERSIONS[:2], RETRIEVED_ON)

    assert version_catalog(versions) == VersionCatalog(
        source_system="eurlex",
        versions={
            "eu/reg/2014/910/oj": Validity("2014-09-17", None),
            "eu/reg/2014/910/2014-09-17": Validity("2014-09-17", "2024-05-19"),
            "eu/reg/2014/910/2024-05-20": Validity("2024-05-20", None),
        },
    )


@pytest.fixture
def eidas_consolidated(sparql_client: FakeSparqlClient) -> list[ConsolidatedVersion]:
    """Konsolidovaná znění eIDAS, jak je Cellar vedl 11. 12. 2026."""
    sparql_client.respond_with_recording(CONSOLIDATED_QUERY, "cellar_eidas_consolidated.json")
    return CellarCatalog(sparql_client).consolidated_versions(EIDAS.celex)


def test_amendment_takes_effect_with_the_first_version_that_consolidates_it(
    eidas_consolidated: list[ConsolidatedVersion],
) -> None:
    found = amendments_of(EIDAS, eidas_consolidated)

    assert found.amendments == [
        Amendment("eu/reg/2024/1183", "eu/reg/2014/910", "2024-05-20"),
        Amendment("eu/dir/2022/2555", "eu/reg/2014/910", "2024-10-18"),
    ]
    assert found.amending_celexes == ["32024R1183", "32022L2555"]


def test_corrigenda_and_earlier_versions_are_left_out_of_amendments_and_counted(
    eidas_consolidated: list[ConsolidatedVersion],
) -> None:
    found = amendments_of(EIDAS, eidas_consolidated)

    corrigenda = [f"32014R0910R({number:02})" for number in range(1, 14)] + [
        f"32024R1183R({number:02})" for number in range(1, 8)
    ]
    assert sorted(found.skipped) == ["02014R0910-20240520", *corrigenda]


def test_act_catalog_names_each_act_once_with_every_amendment() -> None:
    eidas = describe_act(EIDAS)
    nis2 = replace(eidas, act_id="eu/dir/2022/2555", source_key="32022L2555")
    amendment = Amendment(nis2.act_id, eidas.act_id, "2024-10-18")

    catalog = act_catalog([eidas, nis2, nis2], [amendment])

    assert catalog == ActCatalog(source_system="eurlex", acts=[eidas, nis2], amendments=[amendment])


def test_only_versions_consolidating_another_act_consolidate_an_amendment(
    eidas_consolidated: list[ConsolidatedVersion],
) -> None:
    assert [
        (version.valid_from, consolidates_amendment(EIDAS, version))
        for version in eidas_consolidated
    ] == [("2014-09-17", False), ("2024-05-20", True), ("2024-10-18", True)]
