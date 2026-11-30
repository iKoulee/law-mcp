"""Testy datových typů e-Sbírky."""

from __future__ import annotations

from datetime import date

import pytest

from conftest import OZ_2026, OZ_IRI, fragment
from esbirka_model import Version, act_version
from law_model import ActVersion

RETRIEVED_ON = date(2026, 11, 30)

# ---------------------------------------------------------------------------
# Version a Fragment
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2025, 12, 31), False),
        (date(2026, 1, 1), True),
        (date(2026, 12, 31), True),
        (date(2027, 1, 1), False),
    ],
)
def test_version_is_effective_from_first_to_last_day_inclusive(day: date, expected: bool) -> None:
    assert OZ_2026.is_effective_on(day) is expected


def test_version_without_end_is_effective_indefinitely() -> None:
    open_ended = Version(iri="v", valid_from="2027-01-01", valid_to=None)

    assert open_ended.is_effective_on(date(2099, 1, 1))


def test_fragment_is_descendant_of_its_ancestors_only() -> None:
    paragraph = fragment("/2/1/5/", "Paragraf")
    letter = fragment("/2/1/5/2/1/", "Pismeno_Lb")
    sibling = fragment("/2/1/6/", "Paragraf")

    assert letter.is_descendant_of(paragraph)
    assert not paragraph.is_descendant_of(letter)
    assert not paragraph.is_descendant_of(paragraph)
    assert not sibling.is_descendant_of(paragraph)


def test_version_is_promulgated_only_for_the_zero_dated_iri() -> None:
    promulgated = Version(
        iri="…/eli/cz/sb/2012/89/0000-00-00", valid_from="2012-03-22", valid_to=None
    )

    assert promulgated.is_promulgated
    assert not OZ_2026.is_promulgated


# ---------------------------------------------------------------------------
# Znění nezávisle na zdroji
# ---------------------------------------------------------------------------


def test_act_version_is_identified_by_the_version_eli() -> None:
    assert act_version(OZ_2026, RETRIEVED_ON) == ActVersion(
        version_id="cz/sb/2012/89/2026-01-01",
        act_id="cz/sb/2012/89",
        valid_from="2026-01-01",
        valid_to="2026-12-31",
        is_promulgated=False,
        source_iri=f"{OZ_IRI}/2026-01-01",
        retrieved_on="2026-11-30",
    )


def test_act_version_of_promulgated_text_keeps_its_effective_date() -> None:
    promulgated = Version(iri=f"{OZ_IRI}/0000-00-00", valid_from="2012-03-22", valid_to=None)

    described = act_version(promulgated, RETRIEVED_ON)

    assert (described.version_id, described.valid_from, described.is_promulgated) == (
        "cz/sb/2012/89/0000-00-00",
        "2012-03-22",
        True,
    )
