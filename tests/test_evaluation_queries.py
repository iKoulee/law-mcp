"""Testy sady testovacích dotazů: čtení TOML souboru a jeho kontrola."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from evaluation_queries import Query, QueryCategory, QuerySetError, read_query_set
from law_model import UnitKind, UnitRef

LEASE_QUERY = """
[[query]]
id = "oz-vypoved-najmu"
category = "lay"
text = "Pronajímatel mi chce dát výpověď z bytu"
relevant = ["cz/sb/2012/89:paragraf:2288"]
"""


def write_queries(directory: Path, queries: str = LEASE_QUERY) -> Path:
    path = directory / "queries.toml"
    path.write_text(f'version = "v1"\n{queries}', encoding="utf-8")
    return path


def test_query_carries_its_category_and_the_relevant_units(tmp_path: Path) -> None:
    query_set = read_query_set(write_queries(tmp_path))

    assert query_set.queries == (
        Query(
            id="oz-vypoved-najmu",
            category=QueryCategory.LAY,
            text="Pronajímatel mi chce dát výpověď z bytu",
            relevant=frozenset({UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "2288")}),
        ),
    )


def test_query_set_carries_its_version_and_the_hash_of_its_file(tmp_path: Path) -> None:
    path = write_queries(tmp_path)

    query_set = read_query_set(path)

    assert query_set.version == "v1"
    assert query_set.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_query_may_carry_a_note_for_its_author(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY + 'note = "Výpovědní důvody pronajímatele."\n')

    assert len(read_query_set(path).queries) == 1


def test_query_set_without_a_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "queries.toml"
    path.write_text(LEASE_QUERY, encoding="utf-8")

    with pytest.raises(QuerySetError, match=r"queries\.toml: chybí pole version"):
        read_query_set(path)


def test_invalid_toml_is_refused_with_the_file_name(tmp_path: Path) -> None:
    path = write_queries(tmp_path, "[[query]\n")

    with pytest.raises(QuerySetError, match=r"queries\.toml: neplatný TOML"):
        read_query_set(path)


def test_unknown_category_is_refused_with_the_query_id(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY.replace('"lay"', '"layman"'))

    with pytest.raises(QuerySetError, match="dotaz oz-vypoved-najmu: neznámá kategorie 'layman'"):
        read_query_set(path)


def test_unknown_field_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY + "weight = 2\n")

    with pytest.raises(QuerySetError, match="dotaz oz-vypoved-najmu: neznámé pole: weight"):
        read_query_set(path)


def test_missing_field_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY.replace('category = "lay"\n', ""))

    with pytest.raises(QuerySetError, match="dotaz oz-vypoved-najmu: chybí pole category"):
        read_query_set(path)


def test_query_without_a_relevant_unit_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY.replace('["cz/sb/2012/89:paragraf:2288"]', "[]"))

    with pytest.raises(QuerySetError, match="dotaz oz-vypoved-najmu: nemá žádnou správnou jedn"):
        read_query_set(path)


def test_malformed_relevant_unit_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY.replace(":paragraf:2288", ":2288"))

    with pytest.raises(QuerySetError, match=r"dotaz oz-vypoved-najmu: .*AKT:JEDNOTKA:ČÍSLO"):
        read_query_set(path)


def test_duplicate_query_id_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, LEASE_QUERY + LEASE_QUERY)

    with pytest.raises(QuerySetError, match="duplicitní ID dotazu oz-vypoved-najmu"):
        read_query_set(path)


def test_query_set_without_a_query_is_refused(tmp_path: Path) -> None:
    path = write_queries(tmp_path, "")

    with pytest.raises(QuerySetError, match=r"queries\.toml: neobsahuje žádný dotaz"):
        read_query_set(path)
