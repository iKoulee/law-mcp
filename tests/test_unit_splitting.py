"""Testy dělení dlouhých jednotek na části po odstavcích."""

from __future__ import annotations

from typing import Self

from conftest import fragment
from esbirka_model import Fragment
from unit_splitting import PlannedPart, part_id, plan_parts, split_into_parts


class Node:
    """Uzel jiného zdroje než e-Sbírky: nemá klíč ve stromu, jen hloubku."""

    def __init__(self, depth: int, text: str, header_lines: int = 0) -> None:
        self.depth = depth
        self.text = text
        self.header_lines = header_lines

    def with_text(self, text: str) -> Self:
        return type(self)(self.depth, text, self.header_lines)


def texts(parts: list[list[Fragment]] | list[list[Node]]) -> list[list[str]]:
    return [[node.text for node in part] for part in parts]


def test_content_within_limit_is_one_part() -> None:
    content = [fragment("/1/1/", "Odstavec_Dc", "(1) A"), fragment("/1/2/", "Odstavec_Dc", "(2) B")]

    assert split_into_parts(content, limit=100) == [content]


def test_subsections_are_packed_greedily_into_parts_within_limit() -> None:
    content = [
        fragment("/1/1/", "Odstavec_Dc", "a" * 40),
        fragment("/1/2/", "Odstavec_Dc", "b" * 40),
        fragment("/1/3/", "Odstavec_Dc", "c" * 40),
    ]

    assert texts(split_into_parts(content, limit=90)) == [["a" * 40, "b" * 40], ["c" * 40]]


def test_letters_stay_with_their_subsection() -> None:
    content = [
        fragment("/1/1/", "Odstavec_Dc", "(1) " + "a" * 30),
        fragment("/1/1/1/", "Pismeno_Lb", "a) " + "x" * 20),
        fragment("/1/2/", "Odstavec_Dc", "(2) " + "b" * 30),
    ]

    parts = split_into_parts(content, limit=70)

    assert [len(part) for part in parts] == [2, 1]


def test_subsection_over_limit_is_split_by_its_letters() -> None:
    content = [
        fragment("/1/1/", "Odstavec_Dc", "(1) úvod:"),
        fragment("/1/1/1/", "Pismeno_Lb", "a) " + "x" * 40),
        fragment("/1/1/2/", "Pismeno_Lb", "b) " + "y" * 40),
        fragment("/1/1/3/", "Pismeno_Lb", "c) " + "z" * 40),
    ]

    parts = split_into_parts(content, limit=100)

    assert texts(parts) == [
        ["(1) úvod:", "a) " + "x" * 40, "b) " + "y" * 40],
        ["c) " + "z" * 40],
    ]


def test_single_line_over_limit_stays_whole() -> None:
    content = [
        fragment("/1/1/", "Odstavec_Dc", "a" * 200),
        fragment("/1/2/", "Odstavec_Dc", "b" * 10),
    ]

    assert texts(split_into_parts(content, limit=50)) == [["a" * 200], ["b" * 10]]


def test_parts_are_cut_at_the_shallowest_level_present() -> None:
    content = [
        fragment("/1/1/1/", "Odstavec_Dc", "a" * 40),
        fragment("/1/1/2/", "Odstavec_Dc", "b" * 40),
    ]

    assert texts(split_into_parts(content, limit=50)) == [["a" * 40], ["b" * 40]]


def test_fragment_over_limit_is_split_by_its_lines() -> None:
    table = fragment("/1/1/", "Tabulka", "\n".join(["a" * 40, "b" * 40, "c" * 40]))

    assert texts(split_into_parts([table], limit=90)) == [
        ["a" * 40 + "\n" + "b" * 40],
        ["c" * 40],
    ]


def test_every_part_of_a_table_repeats_its_header() -> None:
    rows = ["Látka | PEL", "a" * 40, "b" * 40, "c" * 40]
    table = fragment("/1/1/", "Tabulka", "\n".join(rows), header_lines=1)

    assert texts(split_into_parts([table], limit=100)) == [
        ["Látka | PEL\n" + "a" * 40 + "\n" + "b" * 40],
        ["Látka | PEL\n" + "c" * 40],
    ]


def test_table_of_header_rows_only_is_split_by_its_lines() -> None:
    table = fragment("/1/1/", "Tabulka", "\n".join(["a" * 40, "b" * 40]), header_lines=2)

    assert texts(split_into_parts([table], limit=50)) == [["a" * 40], ["b" * 40]]


def test_splits_any_node_with_depth_text_and_header_lines() -> None:
    article = Node(1, "Článek 1")
    paragraph = Node(2, "a" * 40)
    table = Node(2, "\n".join(["Látka | PEL", "b" * 40, "c" * 40]), header_lines=1)

    assert texts(split_into_parts([article, paragraph, table], limit=60)) == [
        ["Článek 1", "a" * 40],
        ["Látka | PEL\n" + "b" * 40],
        ["Látka | PEL\n" + "c" * 40],
    ]


def test_plan_parts_gives_part_one_the_members_outside_content() -> None:
    heading = Node(2, "Nadpis")
    first, second = Node(2, "a" * 40), Node(2, "b" * 40)

    parts = plan_parts([first, second], members=[heading, first, second], text_limit=50)

    assert [(part.number, part.count) for part in parts] == [(1, 2), (2, 2)]
    assert [part.content for part in parts] == [[first], [second]]
    assert [part.members for part in parts] == [[heading, first], [second]]


def test_part_of_a_split_unit_is_identified_by_its_number() -> None:
    part = PlannedPart[Node](content=[], members=[], number=2, count=3)

    assert part_id("akt/zneni/par_5", part) == "akt/zneni/par_5#2"


def test_unit_in_one_part_keeps_its_own_id() -> None:
    part = PlannedPart[Node](content=[], members=[], number=1, count=1)

    assert part_id("akt/zneni/par_5", part) == "akt/zneni/par_5"
