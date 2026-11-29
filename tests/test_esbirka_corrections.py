"""Testy oprav dat e-Sbírky: uplatnění na jednotky, vyhodnocení a načítání ze souborů."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from conftest import fragment
from esbirka_corrections import (
    Correction,
    CorrectionError,
    Expectation,
    Operation,
    Outcome,
    Status,
    TomlCorrections,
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


# ---------------------------------------------------------------------------
# Načítání oprav ze souborů
# ---------------------------------------------------------------------------

DPH = "sb/2004/235"
DPH_CORRECTION_TOML = """
[[correction]]
id        = "dph-57-cizi-nadpis"
target    = "§ 57"
operation = "clear_group_heading"
expect    = { group_heading = "Nájem nemovité věci" }
reason    = "§ 57 nepatří pod nadpis § 56a."
found     = 2026-11-29
"""


def corrections_in(root: Path, content: str) -> TomlCorrections:
    """Adresář oprav se souborem zákona o DPH daného obsahu."""
    path = root / f"{DPH}.toml"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    return TomlCorrections(root)


def test_corrections_of_an_act_are_read_from_its_file(tmp_path: Path) -> None:
    corrections = corrections_in(tmp_path, DPH_CORRECTION_TOML).for_act(DPH)

    assert corrections == [
        Correction(
            id="dph-57-cizi-nadpis",
            target="§ 57",
            operation=Operation.CLEAR_GROUP_HEADING,
            expect=Expectation(group_heading="Nájem nemovité věci"),
            reason="§ 57 nepatří pod nadpis § 56a.",
            found=date(2026, 11, 29),
        )
    ]


def test_act_without_a_file_has_no_corrections(tmp_path: Path) -> None:
    assert TomlCorrections(tmp_path).for_act("sb/2012/89") == []


def test_file_without_corrections_is_valid(tmp_path: Path) -> None:
    assert corrections_in(tmp_path, "").for_act(DPH) == []


def test_error_names_the_file_and_the_correction(tmp_path: Path) -> None:
    content = DPH_CORRECTION_TOML.replace("clear_group_heading", "clear_everything")

    with pytest.raises(CorrectionError, match=r"235\.toml.*dph-57-cizi-nadpis"):
        corrections_in(tmp_path, content).for_act(DPH)


@pytest.mark.parametrize(
    ("valid", "invalid", "message"),
    [
        ("clear_group_heading", "clear_everything", "clear_everything"),
        ('reason    = "§ 57 nepatří pod nadpis § 56a."', "", "reason"),
        ("expect ", "expext ", "expext"),
        ("group_heading =", "heading =", "heading"),
        ("found     = 2026-11-29", 'found = "včera"', "found"),
        ('target    = "§ 57"', "target = 57", "target"),
        ("[[correction]]", "[[correction]", "TOML"),
        ("[[correction]]", "[[corection]]", "corection"),
    ],
    ids=[
        "unknown operation",
        "missing field",
        "unknown field",
        "unknown expectation",
        "found is not a date",
        "target is not text",
        "invalid TOML",
        "unknown table",
    ],
)
def test_invalid_file_is_an_error(tmp_path: Path, valid: str, invalid: str, message: str) -> None:
    content = DPH_CORRECTION_TOML.replace(valid, invalid)

    with pytest.raises(CorrectionError, match=message):
        corrections_in(tmp_path, content).for_act(DPH)


def test_duplicate_id_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(CorrectionError, match="dph-57-cizi-nadpis"):
        corrections_in(tmp_path, DPH_CORRECTION_TOML * 2).for_act(DPH)


# ---------------------------------------------------------------------------
# Opravy uložené v repozitáři
# ---------------------------------------------------------------------------

REPOSITORY_CORRECTIONS = Path(__file__).parent.parent / "corrections"
REPOSITORY_FILES = sorted(REPOSITORY_CORRECTIONS.rglob("*.toml"))


def act_of(path: Path) -> str:
    return path.relative_to(REPOSITORY_CORRECTIONS).with_suffix("").as_posix()


@pytest.mark.parametrize("path", REPOSITORY_FILES, ids=act_of)
def test_repository_file_holds_valid_corrections(path: Path) -> None:
    assert TomlCorrections(REPOSITORY_CORRECTIONS).for_act(act_of(path))


@pytest.mark.parametrize(
    ("act", "target", "carried_heading"),
    [
        ("sb/2004/235", "§ 57", "Nájem nemovité věci"),
        ("sb/2020/12", "§ 9r", "Prokazující"),
    ],
)
def test_repository_clears_the_known_wrongly_carried_headings(
    act: str, target: str, carried_heading: str
) -> None:
    corrections = TomlCorrections(REPOSITORY_CORRECTIONS).for_act(act)

    assert [(c.target, c.operation, c.expect.group_heading) for c in corrections] == [
        (target, Operation.CLEAR_GROUP_HEADING, carried_heading)
    ]
