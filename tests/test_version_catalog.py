"""Testy katalogu vyhlášených znění: porovnání se známými zněními a soubor katalogu."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import OZ_ACT_VERSION
from law_model import ActVersion
from version_catalog import (
    WITHDRAWAL_ALLOWANCE,
    CatalogFileError,
    ImplausibleCatalogError,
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


def known_versions(count: int) -> list[ActVersion]:
    return [
        replace(OZ_ACT_VERSION, version_id=f"cz/sb/2000/{number}/2026-01-01")
        for number in range(count)
    ]


def test_review_refuses_an_empty_catalog() -> None:
    with pytest.raises(ImplausibleCatalogError, match="žádné znění"):
        catalog_of().review([OZ_ACT_VERSION])


def test_review_refuses_a_catalog_that_would_withdraw_most_known_versions() -> None:
    known = known_versions(WITHDRAWAL_ALLOWANCE * 3)
    catalog = catalog_of(*(validity_of(v.version_id, v.valid_from, v.valid_to) for v in known[:1]))

    with pytest.raises(ImplausibleCatalogError, match=f"{len(known) - 1} z {len(known)}"):
        catalog.review(known)


def test_review_withdraws_as_many_versions_as_the_caller_allows() -> None:
    known = known_versions(WITHDRAWAL_ALLOWANCE * 3)
    catalog = catalog_of(*(validity_of(v.version_id, v.valid_from, v.valid_to) for v in known[:1]))

    review = catalog.review(known, allowed_withdrawals=len(known) - 1)

    assert review.withdrawn == known[1:]


def test_review_allows_withdrawing_a_few_versions() -> None:
    known = known_versions(WITHDRAWAL_ALLOWANCE + 1)
    listed = known[WITHDRAWAL_ALLOWANCE:]
    catalog = catalog_of(*(validity_of(v.version_id, v.valid_from, v.valid_to) for v in listed))

    review = catalog.review(known)

    assert review.withdrawn == known[:WITHDRAWAL_ALLOWANCE]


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
