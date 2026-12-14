"""Testy výběru znění k vektorizaci ze záznamů dumpu 001."""

from __future__ import annotations

import gzip
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from conftest import DUMP_FIXTURES
from esbirka_model import IRI_BASE, PROMULGATED_VERSION_SUFFIX, Version
from esbirka_scope import (
    History,
    ScopeSummary,
    end_at_repeal,
    main,
    repeal_days,
    select_versions,
    summarize,
)
from esbirka_version_dump import UnitCount, VersionRecord

DAY = date(2026, 12, 2)
ACT = "sb/2012/89"


def record(valid_from: str, valid_to: str | None = None, *, act: str = ACT) -> VersionRecord:
    """Konsolidované znění zákona ve Sbírce zákonů, které je vyhlášené a nezrušené."""
    return VersionRecord(
        version=Version(
            iri=f"{IRI_BASE}eli/cz/{act}/{valid_from}", valid_from=valid_from, valid_to=valid_to
        ),
        document_id=1,
        act=act,
        citation="1/2000 Sb.",
        title="Zákon",
        collection=act.split("/")[0],
        subtype="ZAKON",
        act_kind="NOPRAKT",
        publication_state="PUBLIKOV",
        repealed_on=None,
        units=UnitCount(paragraphs=1),
    )


def promulgated(valid_from: str, *, act: str = ACT) -> VersionRecord:
    """Vyhlášené znění: text, jak vyšel ve Sbírce, bez konce účinnosti."""
    consolidated = record(valid_from, act=act)
    iri = f"{IRI_BASE}eli/cz/{act}{PROMULGATED_VERSION_SUFFIX}"
    return replace(consolidated, version=replace(consolidated.version, iri=iri))


def test_select_versions_picks_the_version_effective_on_the_day() -> None:
    past = record("2025-01-01", "2025-12-31")
    current = record("2026-01-01")

    assert select_versions([past, current], DAY) == [current]


def test_select_versions_picks_a_version_of_every_act() -> None:
    civil_code = record("2026-01-01")
    corporations_act = record("2024-07-19", act="sb/2012/90")

    assert select_versions([civil_code, corporations_act], DAY) == [civil_code, corporations_act]


def test_select_versions_adds_the_promulgated_future_versions() -> None:
    current = record("2026-01-01", "2026-12-31")
    future = record("2027-01-01")

    assert select_versions([current, future], DAY) == [current, future]


def test_select_versions_adds_the_past_versions_in_force_since_the_start_of_history() -> None:
    older = record("2013-01-01", "2013-12-31")
    past = record("2014-01-01", "2025-12-31")
    current = record("2026-01-01")

    selected = select_versions([older, past, current], DAY, History(date(2014, 6, 1)))

    assert selected == [past, current]


def test_select_versions_adds_no_promulgated_text_of_a_consolidated_act_to_history() -> None:
    text = promulgated("2014-01-01")
    current = record("2026-01-01")

    selected = select_versions([text, current], DAY, History(date(2014, 1, 1)))

    assert selected == [current]


def test_select_versions_of_a_treaty_picks_its_promulgated_version() -> None:
    treaty = promulgated("2000-01-05", act="sm/2000/1")

    assert select_versions([treaty], DAY) == [treaty]


def test_select_versions_prefers_the_consolidated_version_to_the_promulgated_one() -> None:
    original = promulgated("2012-03-22")
    current = record("2026-01-01")

    assert select_versions([original, current], DAY) == [current]


def test_select_versions_skips_an_act_without_an_effective_version() -> None:
    expired = record("2020-01-01", "2020-12-31")

    assert select_versions([expired], DAY) == []


def test_select_versions_skips_an_act_whose_consolidated_versions_have_ended() -> None:
    original = promulgated("1996-04-19")
    last = record("1996-04-19", "2025-12-31")

    assert select_versions([original, last], DAY) == []


def test_select_versions_skips_a_version_that_is_not_published() -> None:
    withdrawn = replace(record("2026-11-01"), publication_state="DEPUBLIK")
    current = record("2026-01-01")

    assert select_versions([current, withdrawn], DAY) == [current]


def test_select_versions_skips_an_act_repealed_by_the_day() -> None:
    repealed = replace(record("2026-01-01"), repealed_on="2026-07-01")

    assert select_versions([repealed], DAY) == []


def test_select_versions_with_repealed_acts_adds_their_versions_in_force_since_the_start() -> None:
    older = replace(record("2019-01-01", "2019-12-31"), repealed_on="2021-01-01")
    last = replace(record("2020-01-01", "2020-12-31"), repealed_on="2021-01-01")

    selected = select_versions([older, last], DAY, History(date(2020, 1, 1), repealed_acts=True))

    assert selected == [last]


def test_select_versions_with_repealed_acts_adds_the_text_of_an_act_never_consolidated() -> None:
    text = promulgated("2010-05-01", act="sm/2010/5")
    repealed = replace(
        text, version=replace(text.version, valid_to="2020-06-30"), repealed_on="2020-07-01"
    )

    selected = select_versions([repealed], DAY, History(date(2020, 1, 1), repealed_acts=True))

    assert selected == [repealed]


def test_select_versions_skips_a_repealed_act_whose_promulgated_version_lacks_the_repeal() -> None:
    # Dump nese datum zrušení u každého znění zvlášť; vyhlášené znění ho často nemá (78/1996 Sb.).
    original = promulgated("1996-04-19")
    last = replace(record("1996-04-19", "2025-12-31"), repealed_on="2026-01-01")

    assert select_versions([original, last], DAY) == []


def test_select_versions_takes_the_repeal_of_the_act_from_its_latest_version() -> None:
    # Starší znění 66/2022 Sb. nesou zrušení, které nejnovější znění už nemá.
    older = replace(record("2024-01-01", "2024-06-30"), repealed_on="2025-04-01")
    latest = record("2025-10-01")

    assert select_versions([older, latest], DAY) == [latest]


def test_select_versions_keeps_an_act_repealed_after_the_day() -> None:
    to_be_repealed = replace(record("2026-01-01", "2026-12-31"), repealed_on="2027-01-01")

    assert select_versions([to_be_repealed], DAY) == [to_be_repealed]


def test_select_versions_skips_acts_outside_the_collection_of_laws_and_treaties() -> None:
    official_journal = record("2026-01-01", act="ul1/2026/5")

    assert select_versions([official_journal], DAY) == []


def test_select_versions_skips_a_pure_amendment() -> None:
    amendment = replace(record("2026-01-01"), act_kind="CISTNOV")

    assert select_versions([amendment], DAY) == []


def test_select_versions_keeps_a_mixed_amendment_with_its_own_provisions() -> None:
    mixed = replace(record("2026-01-01"), act_kind="SMISNOV")

    assert select_versions([mixed], DAY) == [mixed]


def test_select_versions_skips_acts_that_are_not_legal_regulations_or_treaties() -> None:
    full_text_republication = replace(record("2026-01-01"), subtype="ZNENIUPL")

    assert select_versions([full_text_republication], DAY) == []


# ---------------------------------------------------------------------------
# Zrušení aktů
# ---------------------------------------------------------------------------


def test_repeal_days_take_the_repeal_of_each_act_from_its_latest_version() -> None:
    older = replace(record("2024-01-01", "2024-06-30"), repealed_on="2025-04-01")
    latest = replace(record("2024-07-01", "2026-12-31"), repealed_on="2027-01-01")
    other_act = record("2026-01-01", act="sb/2012/90")

    assert repeal_days([older, latest, other_act]) == {ACT: "2027-01-01"}


def test_end_at_repeal_ends_an_open_version_the_day_before_the_repeal() -> None:
    # Vyhlášené znění podle konvence e-Sbírky nekončí ani u zrušeného aktu (242/2026 Sb.).
    original = replace(promulgated("2026-11-20"), repealed_on="2028-12-31")

    (ended,) = end_at_repeal([original])

    assert ended == replace(original, version=replace(original.version, valid_to="2028-12-30"))


def test_end_at_repeal_keeps_the_end_e_sbirka_gave_a_version() -> None:
    # 270/2024 Sb.: zrušen 1. 11. 2024, poslední znění přesto končí 30. 11. 2024.
    last = replace(record("2024-10-30", "2024-11-30"), repealed_on="2024-11-01")

    assert end_at_repeal([last]) == [last]


def test_end_at_repeal_keeps_a_version_that_starts_after_the_repeal() -> None:
    # 266/2006 Sb.: zrušen 1. 10. 2015, poslední znění začíná 1. 1. 2017 a nekončí.
    later = replace(record("2017-01-01"), repealed_on="2015-10-01")

    assert end_at_repeal([later]) == [later]


# ---------------------------------------------------------------------------
# Souhrn rozsahu
# ---------------------------------------------------------------------------


def test_summarize_counts_the_acts_and_units_of_current_versions() -> None:
    selected = [record("2026-01-01"), record("2026-01-01", act="sb/2012/90")]

    assert summarize(selected, DAY) == {
        ("sb", "ZAKON"): ScopeSummary(
            acts=2, current_versions=2, current_units=UnitCount(paragraphs=2)
        )
    }


def test_summarize_counts_future_versions_apart_from_current_ones() -> None:
    selected = [record("2026-01-01", "2026-12-31"), record("2027-01-01")]

    summary = summarize(selected, DAY)[("sb", "ZAKON")]

    assert summary == ScopeSummary(
        acts=1,
        current_versions=1,
        current_units=UnitCount(paragraphs=1),
        future_versions=1,
        future_units=UnitCount(paragraphs=1),
    )


def test_scope_summaries_of_separate_groups_add_up() -> None:
    laws = ScopeSummary(acts=2, current_versions=2, current_units=UnitCount(paragraphs=5))
    treaties = ScopeSummary(
        acts=1, current_versions=1, future_versions=1, future_units=UnitCount(articles=3)
    )

    assert laws + treaties == ScopeSummary(
        acts=3,
        current_versions=3,
        current_units=UnitCount(paragraphs=5),
        future_versions=1,
        future_units=UnitCount(articles=3),
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def gzipped_versions_excerpt(directory: Path) -> Path:
    dump = directory / "001PravniAktZneni.json.gz"
    dump.write_bytes(gzip.compress((DUMP_FIXTURES / "versions_excerpt.json").read_bytes()))
    return dump


def output_row(output: str, label: str) -> list[str]:
    return next(line.split() for line in output.splitlines() if line.startswith(label))


def test_main_prints_the_totals_of_the_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([str(gzipped_versions_excerpt(tmp_path)), "--date", DAY.isoformat()])

    # akty, účinná znění, §, čl., přílohy, budoucí znění, jednotky budoucích znění
    assert output_row(capsys.readouterr().out, "Celkem") == [
        "Celkem",
        "3",
        "3",
        "16",
        "8",
        "2",
        "1",
        "13",
    ]
