"""Testy oprav dat e-Sbírky: uplatnění na jednotky, vyhodnocení a načítání ze souborů."""

from __future__ import annotations

from datetime import date

from conftest import fragment
from esbirka_corrections import (
    Correction,
    Expectation,
    Operation,
    Outcome,
    Status,
    apply_corrections,
    review_corrections,
)
from esbirka_model import EsbirkaChunk, Unit

FOUND = date(2026, 11, 29)


# ---------------------------------------------------------------------------
# Pomocné konstrukce
# ---------------------------------------------------------------------------


def unit(label: str, *, heading: str = "", group_heading: str = "") -> Unit:
    """Jednotka (paragraf) jen s údaji, podle kterých se opravy řídí."""
    anchor = fragment("/1/", "Paragraf", label)
    return Unit(
        unit="paragraf",
        label=label,
        anchor=anchor,
        number=label.removeprefix("§ "),
        id_suffix=label.replace(" ", "_"),
        heading=heading,
        group_heading=group_heading,
        breadcrumb="",
        content=[],
        members=[anchor],
    )


def chunk(
    label: str, *, group_heading: str = "", corrections: tuple[str, ...] = (), part: int = 1
) -> EsbirkaChunk:
    """Chunk jen s údaji, podle kterých se opravy vyhodnocují."""
    return EsbirkaChunk(
        id=f"{label}#{part}",
        number=label,
        heading="",
        text="",
        breadcrumb="",
        source="test",
        label=label,
        group_heading=group_heading,
        corrections=list(corrections),
        part=part,
    )


def clear_group_heading(target: str, expected: str, correction_id: str = "oprava") -> Correction:
    return Correction(
        id=correction_id,
        target=target,
        operation=Operation.CLEAR_GROUP_HEADING,
        expect=Expectation(group_heading=expected),
        reason="Nadpis k paragrafu nepatří.",
        found=FOUND,
    )


# ---------------------------------------------------------------------------
# Uplatnění oprav na jednotky
# ---------------------------------------------------------------------------


def test_clear_group_heading_removes_the_group_heading_of_its_target() -> None:
    units = [unit("§ 56a", heading="Nájem"), unit("§ 57", group_heading="Nájem")]

    corrected = apply_corrections(units, [clear_group_heading("§ 57", expected="Nájem")])

    assert corrected[1].group_heading == ""


def test_applied_correction_is_recorded_on_its_target() -> None:
    units = [unit("§ 57", group_heading="Nájem")]

    corrected = apply_corrections(units, [clear_group_heading("§ 57", "Nájem", "dph-57")])

    assert corrected[0].corrections == ("dph-57",)


def test_correction_leaves_other_units_untouched() -> None:
    units = [unit("§ 56", group_heading="Nájem"), unit("§ 57", group_heading="Nájem")]

    corrected = apply_corrections(units, [clear_group_heading("§ 57", expected="Nájem")])

    assert corrected[0] == units[0]


def test_correction_is_not_applied_when_its_expectation_does_not_hold() -> None:
    """Zdroj se změnil (oprava v e-Sbírce, novela): oprava je zastaralá."""
    units = [unit("§ 57", group_heading="Výchova a vzdělávání")]

    corrected = apply_corrections(units, [clear_group_heading("§ 57", expected="Nájem")])

    assert corrected == units


def test_correction_is_not_applied_when_its_target_is_ambiguous() -> None:
    units = [unit("Čl. 1", group_heading="Nájem"), unit("Čl. 1", group_heading="Nájem")]

    corrected = apply_corrections(units, [clear_group_heading("Čl. 1", expected="Nájem")])

    assert corrected == units


# ---------------------------------------------------------------------------
# Vyhodnocení oprav nad hotovými chunky
# ---------------------------------------------------------------------------


def test_correction_recorded_on_a_chunk_is_reported_as_applied() -> None:
    correction = clear_group_heading("§ 57", "Nájem", "dph-57")

    outcomes = review_corrections([correction], [chunk("§ 57", corrections=("dph-57",))])

    assert outcomes == [Outcome(correction, Status.APPLIED)]


def test_correction_of_a_changed_target_is_reported_as_stale_with_what_was_found() -> None:
    correction = clear_group_heading("§ 57", expected="Nájem")

    outcomes = review_corrections([correction], [chunk("§ 57", group_heading="Výchova")])

    assert outcomes == [Outcome(correction, Status.STALE, found="Výchova")]


def test_correction_without_a_target_is_reported_as_missing() -> None:
    correction = clear_group_heading("§ 57", expected="Nájem")

    outcomes = review_corrections([correction], [chunk("§ 56")])

    assert outcomes == [Outcome(correction, Status.MISSING)]


def test_correction_with_several_targets_is_reported_as_ambiguous() -> None:
    correction = clear_group_heading("Čl. 1", expected="Nájem")

    outcomes = review_corrections([correction], [chunk("Čl. 1"), chunk("Čl. 1")])

    assert outcomes == [Outcome(correction, Status.AMBIGUOUS)]


def test_parts_of_a_split_unit_are_one_target() -> None:
    correction = clear_group_heading("§ 57", "Nájem", "dph-57")
    parts = [
        chunk("§ 57", corrections=("dph-57",), part=1),
        chunk("§ 57", corrections=("dph-57",), part=2),
    ]

    outcomes = review_corrections([correction], parts)

    assert outcomes == [Outcome(correction, Status.APPLIED)]
