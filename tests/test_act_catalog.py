"""Testy katalogu všech aktů zdroje: soubor, který zapisuje esbirka_load.py a čte indexer."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from act_catalog import ActCatalog, ActCatalogFileError, read_act_catalog, write_act_catalog
from conftest import OZ_ACT
from law_model import (
    Amendment,
    ApplicationDay,
    ApplicationKind,
    Correction,
    Repeal,
    UnitChange,
    UnitChangeKind,
    UnitKind,
)

AMENDMENT_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2025/270",
    source_key="sb/2025/270",
    source_iri="https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2025/270",
    year=2025,
    number="270",
    citation="270/2025 Sb.",
    title="Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník",
)
CATALOG = ActCatalog(
    source_system="esbirka",
    acts=[OZ_ACT, AMENDMENT_ACT],
    amendments=[Amendment("cz/sb/2025/270", "cz/sb/2012/89", "2026-01-01")],
    repeals=[Repeal("cz/sb/2025/270", "2026-01-02")],
    unit_changes=[
        UnitChange(
            "cz/sb/2012/89",
            UnitKind.PARAGRAPH,
            "2079",
            "2026-01-01",
            "cz/sb/2025/270",
            UnitChangeKind.AMENDED,
        )
    ],
)


def test_catalog_file_keeps_the_acts_amendments_repeals_and_unit_changes(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"

    write_act_catalog(path, CATALOG)

    assert read_act_catalog(path) == CATALOG


def test_file_of_another_shape_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text('{"format_version": 99}', encoding="utf-8")

    with pytest.raises(ActCatalogFileError, match=r"acts\.json"):
        read_act_catalog(path)


def test_file_without_a_field_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 3, "source_system": "esbirka", "acts": [{}], "amendments": [], '
        '"repeals": [], "unit_changes": []}',
        encoding="utf-8",
    )

    with pytest.raises(ActCatalogFileError, match="chybí"):
        read_act_catalog(path)


def test_invalid_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text("{", encoding="utf-8")

    with pytest.raises(ActCatalogFileError, match="JSON"):
        read_act_catalog(path)


def test_file_of_format_1_is_read_without_repeals(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 1, "source_system": "esbirka", "acts": [], "amendments": []}',
        encoding="utf-8",
    )

    assert read_act_catalog(path) == ActCatalog("esbirka", acts=[], amendments=[])


def test_file_of_format_2_is_read_without_unit_changes(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 2, "source_system": "esbirka", "acts": [], "amendments": [], '
        '"repeals": []}',
        encoding="utf-8",
    )

    assert read_act_catalog(path) == ActCatalog("esbirka", acts=[], amendments=[])


def test_unit_change_of_an_unknown_kind_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 3, "source_system": "esbirka", "acts": [], "amendments": [], '
        '"repeals": [], "unit_changes": [{"act_id": "cz/sb/2012/89", "unit": "paragraf", '
        '"number": "1", "effective_from": "2026-01-01", "amending_act_id": "cz/sb/2025/270", '
        '"kind": "presunuta"}]}',
        encoding="utf-8",
    )

    with pytest.raises(ActCatalogFileError, match="presunuta"):
        read_act_catalog(path)


AI_ACT_CATALOG = ActCatalog(
    source_system="eurlex",
    acts=[],
    amendments=[],
    corrections=[
        Correction(
            "eu/reg/2024/1689",
            "2026-03-27",
            "32024R1689R(03)",
            "http://data.europa.eu/eli/reg/2024/1689/corrigendum/2026-03-27/oj",
        )
    ],
    application_days=[
        ApplicationDay("eu/reg/2024/1689", "2025-02-02", ApplicationKind.PART, "čl. 113 písm. a)")
    ],
)


def test_catalog_file_keeps_the_corrections_and_application_days(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"

    write_act_catalog(path, AI_ACT_CATALOG)

    assert read_act_catalog(path) == AI_ACT_CATALOG


def test_file_of_format_3_is_read_without_corrections_and_application_days(
    tmp_path: Path,
) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 3, "source_system": "eurlex", "acts": [], "amendments": [], '
        '"repeals": [], "unit_changes": []}',
        encoding="utf-8",
    )

    assert read_act_catalog(path) == ActCatalog("eurlex", acts=[], amendments=[])


def test_application_day_of_an_unknown_kind_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "acts.json"
    path.write_text(
        '{"format_version": 4, "source_system": "eurlex", "acts": [], "amendments": [], '
        '"repeals": [], "unit_changes": [], "corrections": [], "application_days": '
        '[{"act_id": "eu/reg/2024/1689", "day": "2025-02-02", "kind": "zitra", "provision": ""}]}',
        encoding="utf-8",
    )

    with pytest.raises(ActCatalogFileError, match="zitra"):
        read_act_catalog(path)
