"""Testy datového modelu nezávislého na zdroji."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from law_model import ActVersion, UnitKind, UnitRef, effective_version


def test_unit_ref_parses_act_unit_and_number() -> None:
    assert UnitRef.parse("cz/sb/2012/89:paragraf:3080") == UnitRef(
        act_id="cz/sb/2012/89", unit=UnitKind.PARAGRAPH, number="3080"
    )


@pytest.mark.parametrize("entry", ["3080", "cz/sb/2012/89:3080", "cz/sb/2012/89:paragraf:30:80"])
def test_unit_ref_rejects_entry_without_act_unit_and_number(entry: str) -> None:
    with pytest.raises(ValueError, match="AKT:JEDNOTKA:ČÍSLO"):
        UnitRef.parse(entry)


def test_unit_ref_rejects_unknown_kind_of_unit() -> None:
    with pytest.raises(ValueError, match=r"'odstavec'.*paragraf, clanek, preambule, priloha"):
        UnitRef.parse("cz/sb/2012/89:odstavec:1")


def test_unit_ref_is_written_the_way_it_is_parsed() -> None:
    entry = "cz/sb/2012/89:paragraf:3080"

    assert str(UnitRef.parse(entry)) == entry


# ---------------------------------------------------------------------------
# Znění účinné ke dni
# ---------------------------------------------------------------------------

VERSION_2026 = ActVersion(
    version_id="cz/sb/2012/89/2026-01-01",
    act_id="cz/sb/2012/89",
    valid_from="2026-01-01",
    valid_to="2026-12-31",
    is_promulgated=False,
    source_iri="",
    retrieved_on="2026-12-02",
)
VERSION_2027 = replace(
    VERSION_2026, version_id="cz/sb/2012/89/2027-01-01", valid_from="2027-01-01", valid_to=None
)
PROMULGATED = replace(
    VERSION_2026,
    version_id="cz/sb/2012/89/0000-00-00",
    valid_from="0000-00-00",
    valid_to=None,
    is_promulgated=True,
)


def test_effective_version_is_the_one_whose_validity_covers_the_day() -> None:
    versions = [VERSION_2026, VERSION_2027]

    assert effective_version(versions, date(2026, 12, 31)) == VERSION_2026
    assert effective_version(versions, date(2027, 1, 1)) == VERSION_2027


def test_no_version_is_effective_before_the_first_one() -> None:
    assert effective_version([VERSION_2026], date(2025, 6, 1)) is None


def test_consolidated_version_takes_precedence_over_the_promulgated_text() -> None:
    assert effective_version([PROMULGATED, VERSION_2026], date(2026, 6, 1)) == VERSION_2026


def test_promulgated_text_is_effective_when_no_consolidated_version_is() -> None:
    assert effective_version([PROMULGATED, VERSION_2026], date(2025, 6, 1)) == PROMULGATED
