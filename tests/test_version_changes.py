"""Testy srovnání jednotek dvou znění téhož aktu."""

from __future__ import annotations

from typing import Any

from version_changes import UnitChanges, compare_units


def part(label: str, content_hash: str, part_number: int = 1) -> dict[str, Any]:
    return {"label": label, "part": part_number, "content_hash": content_hash}


def test_unit_with_another_content_hash_changed() -> None:
    old = [part("§ 1", "a"), part("§ 2", "b")]
    new = [part("§ 1", "a"), part("§ 2", "B")]

    assert compare_units(old, new) == UnitChanges(added=[], removed=[], changed=["§ 2"])


def test_unit_only_the_new_version_has_was_added_and_one_it_lacks_removed() -> None:
    old = [part("§ 1", "a"), part("§ 2", "b")]
    new = [part("§ 1", "a"), part("§ 2a", "c")]

    assert compare_units(old, new) == UnitChanges(added=["§ 2a"], removed=["§ 2"], changed=[])


def test_unit_split_into_more_parts_changed() -> None:
    old = [part("§ 1", "a")]
    new = [part("§ 1", "a"), part("§ 1", "x", part_number=2)]

    assert compare_units(old, new).changed == ["§ 1"]


def test_units_of_the_same_label_are_compared_in_their_order() -> None:
    """Přílohy smlouvy mají vlastní Čl. 1; srovnává se první s prvním."""
    old = [part("Čl. 1", "a"), part("Čl. 1", "b")]
    new = [part("Čl. 1", "a"), part("Čl. 1", "B")]

    assert compare_units(old, new).changed == ["Čl. 1"]


def test_changes_follow_the_order_of_the_new_version_then_removed_ones() -> None:
    old = [part("§ 3", "c"), part("§ 1", "a")]
    new = [part("§ 1", "A"), part("§ 3", "C")]

    assert compare_units(old, new).changed == ["§ 1", "§ 3"]
