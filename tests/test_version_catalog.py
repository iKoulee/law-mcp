"""Testy katalogu vyhlášených znění: porovnání se známými zněními a soubor katalogu."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import OZ_ACT_VERSION
from version_catalog import (
    CatalogFileError,
    Validity,
    VersionCatalog,
    read_catalog,
    write_catalog,
)

OZ_2027 = replace(
    OZ_ACT_VERSION,
    version_id="cz/sb/2012/89/2027-01-01",
    valid_from="2027-01-01",
    valid_to=None,
)


def catalog_of(*versions: tuple[str, Validity]) -> VersionCatalog:
    return VersionCatalog(source_system="esbirka", versions=dict(versions))


def validity_of(version_id: str, valid_from: str, valid_to: str | None) -> tuple[str, Validity]:
    return version_id, Validity(valid_from=valid_from, valid_to=valid_to)


def test_review_names_a_known_version_the_catalog_no_longer_lists_as_withdrawn() -> None:
    catalog = catalog_of(validity_of(OZ_2027.version_id, "2027-01-01", None))

    review = catalog.review([OZ_ACT_VERSION, OZ_2027])

    assert review.withdrawn == [OZ_ACT_VERSION]


def test_review_gives_a_known_version_whose_validity_changed_the_validity_of_the_catalog() -> None:
    catalog = catalog_of(
        validity_of(OZ_ACT_VERSION.version_id, OZ_ACT_VERSION.valid_from, "2026-06-30"),
        validity_of(OZ_2027.version_id, "2027-01-01", None),
    )

    review = catalog.review([OZ_ACT_VERSION, OZ_2027])

    assert review.revalidated == [replace(OZ_ACT_VERSION, valid_to="2026-06-30")]


def test_written_catalog_reads_back_the_same(tmp_path: Path) -> None:
    catalog = catalog_of(
        validity_of(OZ_ACT_VERSION.version_id, "2026-01-01", "2026-06-30"),
        validity_of(OZ_2027.version_id, "2027-01-01", None),
    )
    path = tmp_path / "catalog.json"

    write_catalog(path, catalog)

    assert read_catalog(path) == catalog


@pytest.mark.parametrize(
    "document",
    [
        [],
        {"format_version": 2, "source_system": "esbirka", "versions": []},
        {"format_version": 1, "versions": []},
        {"format_version": 1, "source_system": "esbirka", "versions": [{"version_id": "x"}]},
    ],
    ids=["bare list", "another format", "without source", "version without validity"],
)
def test_read_catalog_rejects_a_file_of_another_shape(tmp_path: Path, document: object) -> None:
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(CatalogFileError, match=r"catalog\.json"):
        read_catalog(path)


def test_read_catalog_rejects_a_file_that_is_not_json(tmp_path: Path) -> None:
    path = tmp_path / "catalog.json"
    path.write_text("{nedokončený", encoding="utf-8")

    with pytest.raises(CatalogFileError, match=r"catalog\.json"):
        read_catalog(path)
