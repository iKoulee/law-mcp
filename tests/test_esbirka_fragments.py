"""Testy skládání stromu fragmentů znění nezávisle na zdroji."""

from __future__ import annotations

from esbirka_fragments import parse_hierarchy


def test_parse_hierarchy_supports_dotted_levels() -> None:
    assert parse_hierarchy("/2/1.5/3/") == ((2,), (1, 5), (3,))
