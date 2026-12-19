"""Testy výstupu nástrojů serveru: jak se akty, ustanovení, členění a změny ukážou čtenáři."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from act_lookup import AmbiguousActError, UnknownActError
from conftest import OZ_ACT, OZ_ACT_VERSION, chunk_row
from law_library import (
    ActChanges,
    ActOnDay,
    ActOutsideDatabaseError,
    FoundActs,
    HistoryEntry,
    LinkedReference,
    NoEffectiveVersionError,
    Overview,
    Provision,
    ProvisionHistory,
    ProvisionReferences,
    ReferenceDirection,
    SearchResult,
    Structure,
)
from law_model import (
    ApplicationDay,
    ApplicationKind,
    Correction,
    Division,
    OutlineEntry,
    Reference,
    ReferenceKind,
    UnitChange,
    UnitChangeKind,
    UnitKind,
)
from law_presentation import (
    MAX_LISTED_OUTSIDE_ACTS,
    MAX_LISTED_REFERRING_ACTS,
    SOURCE_NOTICES,
    AnswerDay,
    czech_date,
    describe_version,
    format_act_changes,
    format_act_outside_database,
    format_acts,
    format_ambiguous_act,
    format_missing_version,
    format_new_versions,
    format_overview,
    format_provision,
    format_provision_history,
    format_references,
    format_search,
    format_structure,
    format_unknown_act,
    unit_count,
)
from law_search import Hit
from unit_label import UnitSelector, unit_label
from version_changes import UnitChanges

OZ_2026 = OZ_ACT_VERSION  # účinné 2026-01-01 až 2026-12-31
JUNE_FIRST = AnswerDay(day=date(2026, 6, 1), today=date(2026, 6, 1))
ANSWER_TODAY = AnswerDay(day=date(2026, 3, 1), today=date(2026, 3, 1))
OZ_2027 = replace(
    OZ_ACT_VERSION, version_id="cz/sb/2012/89/2027-01-01", valid_from="2027-01-01", valid_to=None
)
PROMULGATED = replace(
    OZ_ACT_VERSION,
    version_id="cz/sb/2012/89/0000-00-00",
    valid_from="0000-00-00",
    valid_to=None,
    is_promulgated=True,
)
PURCHASE_ROW = chunk_row(
    "a",
    text="(1) Kupní smlouvou se prodávající zavazuje…",
    number="2079",
    label="§ 2079",
    heading="Základní ustanovení",
    breadcrumb="ČÁST ČTVRTÁ > HLAVA II > Koupě",
    eli="/eli/test",
)


def test_czech_date_writes_day_and_month_without_leading_zeros() -> None:
    assert czech_date("2026-01-01") == "1. 1. 2026"


def test_version_is_described_by_its_validity() -> None:
    assert describe_version(OZ_2026) == "znění účinné od 1. 1. 2026 do 31. 12. 2026"
    assert describe_version(OZ_2027) == "znění účinné od 1. 1. 2027"
    assert describe_version(PROMULGATED) == "vyhlášené znění"


def test_unit_count_declines_the_noun() -> None:
    assert [unit_count(count) for count in (1, 3, 5)] == ["1 jednotka", "3 jednotky", "5 jednotek"]


def test_search_result_names_the_act_label_heading_and_validity() -> None:
    result = SearchResult(act=None, hits=[Hit(row=PURCHASE_ROW, similarity=0.76)])

    output = format_search("kupní smlouva", JUNE_FIRST, result)

    assert output == (
        "Stav ke dni 1. 6. 2026 (dnes).\n"
        "\n"
        "# Výsledky hledání: „kupní smlouva“ (účinné k 1. 6. 2026)\n"
        "\n"
        "### [1] 89/2012 Sb., § 2079 – Základní ustanovení\n"
        "*ČÁST ČTVRTÁ > HLAVA II > Koupě*\n"
        "\n"
        "(1) Kupní smlouvou se prodávající zavazuje…\n"
        "\n"
        "*účinné od 1. 1. 2026 | relevance: 76.00%*\n"
        "\n---\n"
    )


def test_search_result_shows_the_group_heading_and_the_part_of_a_split_unit() -> None:
    row = PURCHASE_ROW | {"group_heading": "Koupě", "part": 2, "part_count": 3}

    output = format_search("koupě", JUNE_FIRST, SearchResult(None, [Hit(row, 0.5)]))

    assert "\n**Koupě**\n" in output
    assert "| část 2 ze 3 (celé ustanovení vrátí get_provision) |" in output


def test_search_result_ends_with_the_notice_of_each_source_once() -> None:
    hits = [Hit(row=PURCHASE_ROW, similarity=0.7), Hit(row=PURCHASE_ROW, similarity=0.6)]
    result = SearchResult(act=None, hits=hits, source_systems=["esbirka", "eurlex"])

    output = format_search("podpis", JUNE_FIRST, result)

    assert output.count(SOURCE_NOTICES["eurlex"]) == 1
    assert output.endswith(f"---\n\n{SOURCE_NOTICES['eurlex']}")


def test_search_result_starts_with_the_day_and_the_data_date_of_each_source_found() -> None:
    hits = [Hit(row=PURCHASE_ROW, similarity=0.7)]
    result = SearchResult(act=None, hits=hits, source_systems=["esbirka", "eurlex"])
    answer_day = AnswerDay(
        day=date(2026, 12, 14),
        today=date(2026, 12, 14),
        data_dates={"esbirka": "2026-12-07", "eurlex": "2026-12-14"},
    )

    output = format_search("koupě", answer_day, result)

    assert output.startswith(
        "Stav ke dni 14. 12. 2026 (dnes). Data e-Sbírky jsou ke dni 7. 12. 2026; "
        "novely vyhlášené později v nich nejsou.\n\n# Výsledky hledání:"
    )


def test_empty_search_result_says_where_it_searched() -> None:
    output = format_search("koupě", JUNE_FIRST, SearchResult(act=OZ_ACT, hits=[]))

    assert output == "Žádné výsledky pro „koupě“ v 89/2012 Sb. (účinné k 1. 6. 2026)."


def test_provision_joins_its_parts_and_appends_footnotes_once() -> None:
    rows = [
        PURCHASE_ROW | {"text": "(1) První.", "part": 1, "footnotes": ["1) Poznámka."]},
        PURCHASE_ROW | {"text": "(2) Druhý.", "part": 2, "footnotes": ["1) Poznámka."]},
    ]

    output = format_provision(
        Provision(act=OZ_ACT, version=OZ_2026, rows=rows), "§ 2079", ANSWER_TODAY
    )

    assert output == (
        "Stav ke dni 1. 3. 2026 (dnes).\n"
        "\n"
        "# 89/2012 Sb., § 2079 – Základní ustanovení\n"
        "Zákon občanský zákoník\n"
        "*ČÁST ČTVRTÁ > HLAVA II > Koupě*\n"
        "\n"
        "(1) První.\n"
        "(2) Druhý.\n"
        "\n"
        "Poznámky pod čarou:\n"
        "1) Poznámka.\n"
        "\n"
        "*znění účinné od 1. 1. 2026 do 31. 12. 2026 | ELI: /eli/test*"
    )


def test_provision_of_another_day_than_today_names_both_days_first() -> None:
    # Gemma zadala jako dnešek 2024-05-20 a znění k tomu dni vydávala za dnešní.
    provision = Provision(act=OZ_ACT, version=OZ_2026, rows=[PURCHASE_ROW])
    answer_day = AnswerDay(day=date(2026, 5, 20), today=date(2026, 12, 14))

    output = format_provision(provision, "§ 2079", answer_day)

    assert output.startswith("Stav ke dni 20. 5. 2026; dnes je 14. 12. 2026.\n\n# 89/2012 Sb.")


def test_provision_of_today_names_today_first() -> None:
    # Model jinak neví, který den je dnes, a znění „dnes“ zasadí do roku, který zná z tréninku.
    provision = Provision(act=OZ_ACT, version=OZ_2026, rows=[PURCHASE_ROW])

    output = format_provision(provision, "§ 2079", ANSWER_TODAY)

    assert output.startswith("Stav ke dni 1. 3. 2026 (dnes).\n\n# 89/2012 Sb.")


def test_provision_of_a_day_after_the_data_date_says_what_the_data_lack() -> None:
    # Novela vyhlášená po stažení dat mohla znění k pozdějšímu dni změnit.
    provision = Provision(act=OZ_ACT, version=OZ_2026, rows=[PURCHASE_ROW])
    answer_day = AnswerDay(
        day=date(2026, 12, 14),
        today=date(2026, 12, 14),
        data_dates={"esbirka": "2026-12-07", "eurlex": "2026-12-01"},
    )

    output = format_provision(provision, "§ 2079", answer_day)

    assert output.startswith(
        "Stav ke dni 14. 12. 2026 (dnes). Data e-Sbírky jsou ke dni 7. 12. 2026; "
        "novely vyhlášené později v nich nejsou.\n\n# 89/2012 Sb."
    )


def test_provision_of_a_day_the_data_cover_says_nothing_about_them() -> None:
    provision = Provision(act=OZ_ACT, version=OZ_2026, rows=[PURCHASE_ROW])
    answer_day = AnswerDay(
        day=date(2021, 5, 1), today=date(2026, 12, 14), data_dates={"esbirka": "2026-12-07"}
    )

    output = format_provision(provision, "§ 2079", answer_day)

    assert output.startswith("Stav ke dni 1. 5. 2021; dnes je 14. 12. 2026.\n\n# 89/2012 Sb.")


def oz_change(day: str, kind: UnitChangeKind = UnitChangeKind.AMENDED) -> UnitChange:
    return UnitChange(OZ_ACT.act_id, UnitKind.PARAGRAPH, "2079", day, "cz/sb/2026/270", kind)


def test_provision_ends_with_its_last_change_and_where_to_find_the_history() -> None:
    provision = Provision(
        act=OZ_ACT,
        version=OZ_2026,
        rows=[PURCHASE_ROW],
        last_change=HistoryEntry(oz_change("2026-01-01"), AMENDING_ACT),
    )

    output = format_provision(provision, "§ 2079", ANSWER_TODAY)

    assert output.endswith(
        "| ELI: /eli/test*\n\n"
        "Poslední změna jednotky: změna s účinností od 1. 1. 2026, 270/2026 Sb.; "
        "všechny změny vrátí provision_history."
    )


def test_provision_ends_with_the_counts_of_its_references_and_where_to_list_them() -> None:
    provision = Provision(
        act=OZ_ACT,
        version=OZ_2026,
        rows=[PURCHASE_ROW],
        outgoing_references=2,
        incoming_references=31,
    )

    output = format_provision(provision, "§ 2079", ANSWER_TODAY)

    assert output.endswith(
        "| ELI: /eli/test*\n\n"
        "Odkazy jednotky: 2 z ní, 31 na ni ze znění účinných ke dni; "
        "vypíše je provision_references."
    )


def test_provision_history_lists_the_changes_with_their_amendments() -> None:
    history = ProvisionHistory(
        act=OZ_ACT,
        changes=[
            HistoryEntry(oz_change("2026-01-01"), AMENDING_ACT),
            HistoryEntry(oz_change("2014-01-01", UnitChangeKind.INSERTED), None),
        ],
    )

    output = format_provision_history(history, "§ 2079")

    assert output == (
        "# Historie změn: 89/2012 Sb., § 2079\n"
        "Zákon občanský zákoník\n"
        "\n"
        f"- 1. 1. 2026 – změna: **270/2026 Sb.** – {AMENDING_ACT.title} (cz/sb/2026/270)\n"
        "- 1. 1. 2014 – vložení: cz/sb/2026/270"
    )


def test_provision_history_without_changes_says_why_there_may_be_none() -> None:
    output = format_provision_history(ProvisionHistory(act=OZ_ACT, changes=[]), "§ 1")

    assert output == (
        "Žádná změna jednotky „§ 1“ aktu 89/2012 Sb. není známa: jednotka se od vyhlášení "
        "nezměnila, nebo zdroj aktu změny jednotek nevede."
    )


EIDAS_ACT = replace(
    OZ_ACT,
    act_id="eu/reg/2014/910",
    source_system="eurlex",
    source_key="32014R0910",
    jurisdiction="eu",
    collection=None,
    year=2014,
    number="910",
    citation="nařízení (EU) č. 910/2014",
    title="Nařízení o elektronické identifikaci",
)
EIDAS_2024 = replace(
    OZ_ACT_VERSION,
    act_id=EIDAS_ACT.act_id,
    version_id="eu/reg/2014/910/2024-10-18",
    valid_from="2024-10-18",
    valid_to=None,
)
EIDAS_ARTICLE = chunk_row("e", text="1. Toto nařízení…", number="1", label="Čl. 1", heading="")


def test_eu_notice_names_the_source_its_license_and_the_authentic_text() -> None:
    notice = SOURCE_NOTICES["eurlex"]

    assert all(
        words in notice
        for words in ("EUR-Lex", "© Evropská unie", "CC BY 4.0", "Formex", "Úředním věstníku")
    )


def test_provision_of_an_eu_act_ends_with_the_notice_of_its_source() -> None:
    provision = Provision(act=EIDAS_ACT, version=EIDAS_2024, rows=[EIDAS_ARTICLE])

    output = format_provision(provision, "čl. 1", ANSWER_TODAY)

    assert output.endswith(f"*\n\n{SOURCE_NOTICES['eurlex']}")


def test_missing_provision_says_which_version_lacks_it() -> None:
    output = format_provision(
        Provision(act=OZ_ACT, version=OZ_2026, rows=[]), "§ 9999", ANSWER_TODAY
    )

    assert output == (
        "89/2012 Sb. nemá ve znění účinném od 1. 1. 2026 do 31. 12. 2026 jednotku „§ 9999“."
    )


def test_acts_are_listed_with_title_identifier_and_effective_version() -> None:
    acts = [ActOnDay(OZ_ACT, OZ_2026), ActOnDay(replace(OZ_ACT, title=""), None)]

    output = format_acts("OZ", date(2026, 6, 1), FoundActs(in_database=acts, outside=[]))

    assert output == (
        "# Akty pro „OZ“ (k 1. 6. 2026)\n"
        "\n"
        "- **89/2012 Sb.** – Zákon občanský zákoník (cz/sb/2012/89); "
        "znění účinné od 1. 1. 2026 do 31. 12. 2026\n"
        "- **89/2012 Sb.** (cz/sb/2012/89); k tomuto dni nemá v databázi účinné znění"
    )


def test_no_act_found_advises_citation() -> None:
    output = format_acts("xyz", date(2026, 6, 1), FoundActs(in_database=[], outside=[]))

    assert output == (
        "Žádný akt neodpovídá „xyz“. Zkus citaci (89/2012 Sb., (EU) 2016/679), "
        "zkratku (OZ, GDPR) nebo slova z názvu aktu."
    )


AMENDING_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2026/270",
    citation="270/2026 Sb.",
    title="Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník",
)


def test_acts_outside_the_database_are_listed_apart_and_capped() -> None:
    outside = [AMENDING_ACT] * (MAX_LISTED_OUTSIDE_ACTS + 2)

    output = format_acts("OZ", date(2026, 6, 1), FoundActs(in_database=[], outside=outside))

    assert output.splitlines()[:4] == [
        "# Akty pro „OZ“ (k 1. 6. 2026)",
        "",
        "Další akty, jejichž text databáze nemá (novely, zrušené a jiné akty):",
        "- **270/2026 Sb.** – Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník "
        "(cz/sb/2026/270)",
    ]
    assert output.endswith(
        f"\n- **270/2026 Sb.** – {AMENDING_ACT.title} (cz/sb/2026/270)\n- … a dalších 2"
    )


PART_FOUR = Division("/dokument/norma/cast_4", "ČÁST ČTVRTÁ", "RELATIVNÍ MAJETKOVÁ PRÁVA")
PURCHASE = Division("/dokument/norma/cast_4/dil_1", "Díl 1", "Koupě")


def test_structure_indents_divisions_by_depth_with_their_unit_ranges() -> None:
    entries = [
        OutlineEntry(PART_FOUR, 1, "§ 1721", "§ 3014", 1290),
        OutlineEntry(PURCHASE, 2, "§ 2079", "§ 2079", 1),
    ]

    output = format_structure(Structure(act=OZ_ACT, version=OZ_2026, entries=entries))

    assert output == (
        "# Členění: 89/2012 Sb. – Zákon občanský zákoník\n"
        "*znění účinné od 1. 1. 2026 do 31. 12. 2026*\n"
        "\n"
        "- ČÁST ČTVRTÁ RELATIVNÍ MAJETKOVÁ PRÁVA (§ 1721 – § 3014, 1290 jednotek)\n"
        "  - Díl 1 Koupě (§ 2079, 1 jednotka)"
    )


def test_structure_without_divisions_says_so() -> None:
    output = format_structure(Structure(act=OZ_ACT, version=OZ_2026, entries=[]))

    assert output.endswith(
        "\n\nZnění nemá členění na části, hlavy ani díly (nebo jim nadpis neodpovídá)."
    )


def test_structure_of_an_eu_act_ends_with_the_notice_of_its_source() -> None:
    entry = OutlineEntry(
        Division("/div_1", "KAPITOLA I", "OBECNÁ USTANOVENÍ"), 1, "Čl. 1", "Čl. 6", 6
    )

    output = format_structure(Structure(act=EIDAS_ACT, version=EIDAS_2024, entries=[entry]))

    assert output.endswith(f"(Čl. 1 – Čl. 6, 6 jednotek)\n\n{SOURCE_NOTICES['eurlex']}")


def test_act_changes_list_new_versions_and_changed_units() -> None:
    changes = ActChanges(
        act=OZ_ACT,
        old=OZ_2026,
        new=OZ_2027,
        versions=[OZ_2027],
        units=UnitChanges(added=["§ 2a"], removed=[], changed=["§ 1", "§ 2"]),
        amendments={},
    )

    output = format_act_changes(changes, date(2026, 6, 1), date(2027, 6, 1))

    assert output == (
        "# Změny 89/2012 Sb. od 1. 6. 2026 do 1. 6. 2027\n"
        "Zákon občanský zákoník\n"
        "\n"
        "Znění, která mezitím nabyla účinnosti:\n"
        "- znění účinné od 1. 1. 2027\n"
        "\n"
        "Srovnání znění účinného k 1. 6. 2026 a k 1. 6. 2027:\n"
        "- změněné (2): § 1, § 2\n"
        "- nové (1): § 2a\n"
        "- zrušené (0)"
    )


def test_act_changes_name_the_amendments_of_each_unit() -> None:
    changes = ActChanges(
        act=OZ_ACT,
        old=OZ_2026,
        new=OZ_2027,
        versions=[OZ_2027],
        units=UnitChanges(added=[], removed=[], changed=["§ 1", "§ 2"]),
        amendments={},
        unit_amendments={"§ 2": [AMENDING_ACT]},
    )

    output = format_act_changes(changes, date(2026, 6, 1), date(2027, 6, 1))

    assert "- změněné (2): § 1, § 2 (270/2026 Sb.)\n" in output


def test_act_changes_without_the_old_version_explain_why_units_are_not_compared() -> None:
    changes = ActChanges(
        act=OZ_ACT, old=None, new=OZ_2027, versions=[OZ_2027], units=None, amendments={}
    )

    output = format_act_changes(changes, date(2020, 1, 1), date(2027, 6, 1))

    assert output.endswith("Jednotky nejde srovnat: databáze nemá znění účinné k 1. 1. 2020.")


def test_act_changes_list_the_amendments_under_the_version_they_made() -> None:
    changes = ActChanges(
        act=OZ_ACT,
        old=None,
        new=OZ_2027,
        versions=[OZ_2027],
        units=None,
        amendments={OZ_2027.version_id: [AMENDING_ACT]},
    )

    output = format_act_changes(changes, date(2026, 6, 1), date(2027, 6, 1))

    assert (
        "- znění účinné od 1. 1. 2027, novely:\n"
        f"  - **270/2026 Sb.** – {AMENDING_ACT.title} (cz/sb/2026/270)\n"
    ) in output


def test_acts_outside_the_database_follow_the_acts_it_has() -> None:
    found = FoundActs(in_database=[ActOnDay(OZ_ACT, OZ_2026)], outside=[AMENDING_ACT])

    output = format_acts("občanský", date(2026, 6, 1), found)

    assert "1. 1. 2026 do 31. 12. 2026\n\nDalší akty, jejichž text databáze nemá" in output


def test_found_acts_say_when_they_are_repealed() -> None:
    found = FoundActs(
        in_database=[ActOnDay(OZ_ACT, OZ_2026)],
        outside=[AMENDING_ACT],
        repealed={OZ_ACT.act_id: "2030-01-01", AMENDING_ACT.act_id: "2027-01-01"},
    )

    lines = format_acts("občanský", date(2026, 6, 1), found).splitlines()

    assert lines[2].endswith("do 31. 12. 2026; zrušen s účinností od 1. 1. 2030")
    assert lines[5].endswith("(cz/sb/2026/270); zrušen s účinností od 1. 1. 2027")


def test_new_versions_are_listed_by_the_day_they_took_effect() -> None:
    output = format_new_versions([ActOnDay(OZ_ACT, OZ_2027)], date(2026, 6, 1), date(2027, 6, 1))

    assert output == (
        "# Znění, která nabyla účinnosti od 1. 6. 2026 do 1. 6. 2027 (1)\n"
        "\n"
        "- 1. 1. 2027: **89/2012 Sb.** – Zákon občanský zákoník"
    )


ZOK_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2012/90",
    source_key="sb/2012/90",
    number="90",
    citation="90/2012 Sb.",
    title="Zákon o obchodních společnostech a družstvech (zákon o obchodních korporacích)",
)


def test_unknown_act_offers_acts_whose_title_matches() -> None:
    output = format_unknown_act(UnknownActError("občanský", [OZ_ACT]))

    assert output == (
        "Akt „občanský“ v databázi není. Podle názvu by mohlo jít o:\n"
        "- **89/2012 Sb.** – Zákon občanský zákoník (cz/sb/2012/89)\n"
        "Zopakuj dotaz s citací aktu."
    )


def test_unknown_act_without_suggestions_advises_find_act() -> None:
    output = format_unknown_act(UnknownActError("xyz", []))

    assert output == "Akt „xyz“ v databázi není. Najdi ho nástrojem find_act."


def test_ambiguous_act_lists_the_candidates() -> None:
    output = format_ambiguous_act(AmbiguousActError("ZOK", [OZ_ACT, ZOK_ACT]))

    assert output.startswith("„ZOK“ odpovídá víc aktům:\n- **89/2012 Sb.**")
    assert output.endswith("Zopakuj dotaz s citací aktu.")


def test_missing_version_lists_the_versions_the_database_has() -> None:
    error = NoEffectiveVersionError(OZ_ACT, date(2020, 1, 1), [OZ_2026, OZ_2027])

    assert format_missing_version(error) == (
        "89/2012 Sb. nemá v databázi znění účinné k 1. 1. 2020. Databáze má:\n"
        "- znění účinné od 1. 1. 2026 do 31. 12. 2026\n"
        "- znění účinné od 1. 1. 2027"
    )


def test_missing_version_of_a_repealed_act_says_when_it_was_repealed() -> None:
    error = NoEffectiveVersionError(OZ_ACT, date(2031, 1, 1), [OZ_2026], "2030-01-01")

    assert format_missing_version(error).startswith(
        "89/2012 Sb. nemá v databázi znění účinné k 1. 1. 2031; "
        "akt je zrušen s účinností od 1. 1. 2030. Databáze má:\n"
    )


def test_overview_counts_acts_and_versions_and_names_the_data_date_of_each_source() -> None:
    data_dates = {"esbirka": "2026-11-27", "eurlex": "2026-12-12"}

    output = format_overview(Overview(acts=2, versions=5, data_dates=data_dates), "vector")

    assert output == (
        "# Databáze zákonů\n"
        "\n"
        "- akty: 2\n"
        "- znění: 5\n"
        "- data e-Sbírky k: 27. 11. 2026\n"
        "- data EUR-Lexu k: 12. 12. 2026\n"
        "- způsob hledání: vector"
    )


def test_overview_of_a_database_without_versions_says_it_has_no_data() -> None:
    output = format_overview(Overview(acts=0, versions=0, data_dates={}), "vector")

    assert "- data: žádná\n" in output


def test_act_outside_the_database_names_the_acts_it_amends() -> None:
    output = format_act_outside_database(ActOutsideDatabaseError(AMENDING_ACT, [OZ_ACT]))

    assert output == (
        f"Text aktu 270/2026 Sb. databáze nemá: **270/2026 Sb.** – {AMENDING_ACT.title} "
        "(cz/sb/2026/270) je v katalogu e-Sbírky, ale databáze vede jen platné předpisy, ne novely, "
        "zrušené a jiné akty.\n"
        "Akt mění tyto akty; ptej se na jejich znění:\n"
        "- **89/2012 Sb.** – Zákon občanský zákoník (cz/sb/2012/89)"
    )


def test_eu_act_outside_the_database_is_in_the_catalog_of_eur_lex() -> None:
    amending = replace(EIDAS_ACT, act_id="eu/reg/2024/1183", citation="nařízení (EU) 2024/1183")

    output = format_act_outside_database(ActOutsideDatabaseError(amending, [EIDAS_ACT]))

    assert "(eu/reg/2024/1183) je v katalogu EUR-Lexu, ale databáze" in output


def test_repealed_act_outside_the_database_says_when_it_was_repealed() -> None:
    error = ActOutsideDatabaseError(AMENDING_ACT, [], repealed_on="2027-01-01")

    output = format_act_outside_database(error)

    assert "(cz/sb/2026/270), zrušen s účinností od 1. 1. 2027, je v katalogu e-Sbírky" in output


def test_act_outside_the_database_amending_nothing_is_only_described() -> None:
    output = format_act_outside_database(ActOutsideDatabaseError(AMENDING_ACT, []))

    assert output.endswith("ne novely, zrušené a jiné akty.")


def reference_to(
    number: str | None, kind: ReferenceKind = ReferenceKind.REFERENCE, citation: str = "citace"
) -> Reference:
    return Reference(
        unit=UnitKind.PARAGRAPH,
        number="2079",
        target_act_id=AMENDING_ACT.act_id,
        target_unit=UnitKind.PARAGRAPH if number else None,
        target_number=number,
        kind=kind,
        citation=citation,
    )


def test_references_from_a_unit_list_the_targets_by_act_with_their_citation_in_the_text() -> None:
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.OUTGOING,
        references=[
            LinkedReference(reference_to("12", citation="§ 12 zákona"), AMENDING_ACT),
            LinkedReference(reference_to(None, ReferenceKind.IMPLEMENTING), AMENDING_ACT),
            LinkedReference(reference_to("3", citation="§ 3"), AMENDING_ACT),
            LinkedReference(replace(reference_to(None), target_act_id="eu/2002/6"), None),
        ],
        version=OZ_2026,
    )

    output = format_references(found, date(2026, 6, 1))

    assert output == (
        "# Odkazy z ustanovení: 89/2012 Sb., § 2079\n"
        "Znění účinné od 1. 1. 2026 do 31. 12. 2026\n"
        "\n"
        "- **270/2026 Sb.** – Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník: "
        "§ 3 („§ 3“), § 12 („§ 12 zákona“), prováděcí předpis („citace“)\n"
        "- akt eu/2002/6, který databáze nezná: celý předpis („citace“)"
    )


def test_unit_without_references_says_the_source_may_not_list_them() -> None:
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.OUTGOING,
        references=[],
        version=OZ_2026,
    )

    output = format_references(found, date(2026, 6, 1))

    assert output == (
        "§ 2079 aktu 89/2012 Sb. ve znění účinném od 1. 1. 2026 do 31. 12. 2026 "
        "na nic neodkazuje, nebo zdroj aktu odkazy nevede."
    )


CONSUMER_ACT = replace(
    OZ_ACT, act_id="cz/sb/1992/634", citation="634/1992 Sb.", title="Zákon o ochraně spotřebitele"
)


def reference_from(number: str, kind: ReferenceKind = ReferenceKind.REFERENCE) -> Reference:
    return Reference(
        UnitKind.PARAGRAPH, number, OZ_ACT.act_id, UnitKind.PARAGRAPH, "2079", kind, "citace"
    )


def test_references_to_a_unit_list_the_referring_units_by_act() -> None:
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.INCOMING,
        references=[
            LinkedReference(reference_from("3"), CONSUMER_ACT),
            LinkedReference(reference_from("3"), CONSUMER_ACT),
            LinkedReference(reference_from("5", ReferenceKind.IMPLEMENTING), CONSUMER_ACT),
            LinkedReference(reference_from("2080"), OZ_ACT),
        ],
    )

    output = format_references(found, date(2026, 6, 1))

    assert output == (
        "# Odkazy na ustanovení: 89/2012 Sb., § 2079\n"
        "Ze znění účinných k 1. 6. 2026\n"
        "\n"
        "- **634/1992 Sb.** – Zákon o ochraně spotřebitele: § 3, § 5 (jako prováděcí předpis)\n"
        "- **89/2012 Sb.** – Zákon občanský zákoník: § 2080"
    )


def test_references_to_an_act_as_a_whole_are_capped_by_referring_acts() -> None:
    referring = [
        replace(CONSUMER_ACT, act_id=f"cz/sb/2000/{number}", citation=f"{number}/2000 Sb.")
        for number in range(MAX_LISTED_REFERRING_ACTS + 2)
    ]
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=None,
        direction=ReferenceDirection.INCOMING,
        references=[LinkedReference(reference_from("1"), act) for act in referring],
    )

    lines = format_references(found, date(2026, 6, 1)).splitlines()

    assert lines[0] == "# Odkazy na akt: 89/2012 Sb."
    assert lines[-1] == "- … a dalších 2 aktů"
    assert len(lines) == 3 + MAX_LISTED_REFERRING_ACTS + 1


def test_unit_nobody_refers_to_says_on_which_day() -> None:
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.INCOMING,
        references=[],
    )

    output = format_references(found, date(2026, 6, 1))

    assert output == (
        "Na 89/2012 Sb., § 2079 neodkazuje žádná jednotka znění účinných k 1. 6. 2026, "
        "nebo zdroj odkazy nevede."
    )


def test_referring_units_of_an_act_are_listed_in_the_order_of_their_numbers() -> None:
    numbers = ["12", "2a", "2", "100"]
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.INCOMING,
        references=[LinkedReference(reference_from(number), CONSUMER_ACT) for number in numbers],
    )

    output = format_references(found, date(2026, 6, 1))

    assert output.endswith(": § 2, § 2a, § 12, § 100")


def test_referring_points_are_listed_in_the_order_of_each_number_of_their_path() -> None:
    numbers = ["1.10.1", "1.2.1", "1.2"]
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.INCOMING,
        references=[
            LinkedReference(
                replace(reference_from("1"), unit=UnitKind.POINT, number=number), CONSUMER_ACT
            )
            for number in numbers
        ],
    )

    output = format_references(found, date(2026, 6, 1))

    assert output.endswith(": bod 1.2, bod 1.2.1, bod 1.10.1")


@pytest.mark.parametrize("unit", list(UnitKind))
def test_referring_unit_of_any_kind_is_listed(unit: UnitKind) -> None:
    referring = replace(reference_from("1"), unit=unit, number="1.1.3")
    found = ProvisionReferences(
        act=OZ_ACT,
        unit=UnitSelector(UnitKind.PARAGRAPH, "2079"),
        direction=ReferenceDirection.INCOMING,
        references=[LinkedReference(referring, CONSUMER_ACT)],
    )

    output = format_references(found, date(2026, 6, 1))

    assert output.endswith(unit_label(UnitSelector(unit, "1.1.3")))


AI_ACT = replace(EIDAS_ACT, act_id="eu/reg/2024/1689", citation="nařízení (EU) 2024/1689")
AI_ACT_OJ = replace(
    EIDAS_2024,
    act_id=AI_ACT.act_id,
    version_id="eu/reg/2024/1689/oj",
    valid_from="2024-08-01",
    valid_to="2026-07-26",
    is_promulgated=True,
)
AI_ACT_APPLICATION = [
    ApplicationDay(AI_ACT.act_id, "2025-02-02", ApplicationKind.PART, "čl. 113 písm. a)"),
    ApplicationDay(AI_ACT.act_id, "2026-08-02", ApplicationKind.ACT, "čl. 113"),
]
AI_ACT_APPLICATION_LINE = (
    "Použitelnost: část aktu od 2. 2. 2025 (čl. 113 písm. a)); celý akt od 2. 8. 2026 "
    "(čl. 113). Znění platí od vstupu aktu v platnost; co se od kdy použije, "
    "stanoví uvedené články."
)
AI_ACT_CORRECTION = Correction(
    AI_ACT.act_id,
    "2026-03-27",
    "32024R1689R(03)",
    "http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj",
)


def test_provision_names_the_application_days_of_its_act_before_the_notice() -> None:
    provision = Provision(
        act=AI_ACT, version=EIDAS_2024, rows=[EIDAS_ARTICLE], application_days=AI_ACT_APPLICATION
    )

    output = format_provision(provision, "čl. 1", ANSWER_TODAY)

    assert output.endswith(f"*\n\n{AI_ACT_APPLICATION_LINE}\n\n{SOURCE_NOTICES['eurlex']}")


def test_application_days_of_a_directive_name_the_transposition() -> None:
    days = [
        ApplicationDay("eu/dir/2022/2555", "2024-10-17", kind, "čl. 41 odst. 1")
        for kind in (
            ApplicationKind.TRANSPOSITION_ADOPTION,
            ApplicationKind.TRANSPOSITION_APPLICATION,
        )
    ]
    provision = Provision(
        act=AI_ACT, version=EIDAS_2024, rows=[EIDAS_ARTICLE], application_days=days
    )

    output = format_provision(provision, "čl. 1", ANSWER_TODAY)

    assert (
        "Použitelnost: předpisy k provedení přijmou státy do 17. 10. 2024 (čl. 41 odst. 1); "
        "předpisy k provedení použijí státy od 17. 10. 2024 (čl. 41 odst. 1)."
    ) in output


def test_provision_from_the_promulgated_text_names_the_corrections_it_lacks() -> None:
    provision = Provision(
        act=AI_ACT,
        version=AI_ACT_OJ,
        rows=[EIDAS_ARTICLE],
        missing_corrections=[AI_ACT_CORRECTION],
    )

    output = format_provision(provision, "čl. 1", ANSWER_TODAY)

    assert (
        "Text je znění vyhlášené v Úředním věstníku a nezahrnuje opravy svého českého textu "
        "vyhlášené 27. 3. 2026 "
        "(http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj)."
    ) in output


def test_structure_names_the_application_days_of_its_act_before_the_notice() -> None:
    structure = Structure(
        act=AI_ACT, version=EIDAS_2024, entries=[], application_days=AI_ACT_APPLICATION
    )

    output = format_structure(structure)

    assert output.endswith(f"{AI_ACT_APPLICATION_LINE}\n\n{SOURCE_NOTICES['eurlex']}")


def test_act_changes_list_the_corrections_published_in_between() -> None:
    changes = ActChanges(
        act=AI_ACT,
        old=AI_ACT_OJ,
        new=AI_ACT_OJ,
        versions=[],
        units=UnitChanges(added=[], removed=[], changed=[]),
        amendments={},
        corrections=[AI_ACT_CORRECTION],
    )

    output = format_act_changes(changes, date(2026, 1, 1), date(2026, 6, 1))

    assert (
        "- žádné\n"
        "\n"
        "Opravy českého textu vyhlášené mezitím (platí zpětně od vyhlášení aktu):\n"
        "- 27. 3. 2026: http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj\n"
        "\n"
        "Srovnání znění"
    ) in output


def test_promulgated_text_lacking_corrections_is_named_by_the_table_of_its_source() -> None:
    unknown_source = replace(OZ_ACT, source_system="jiny")
    provision = Provision(
        act=unknown_source,
        version=PROMULGATED,
        rows=[PURCHASE_ROW],
        missing_corrections=[AI_ACT_CORRECTION],
    )

    output = format_provision(provision, "§ 2079", ANSWER_TODAY)

    assert "Text je vyhlášené znění a nezahrnuje opravy svého českého textu" in output
    assert "Úředním věstníku" not in output
