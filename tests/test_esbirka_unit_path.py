"""Testy pravidla, které z cesty uzlu e-Sbírky určí jednotku znění."""

from __future__ import annotations

from esbirka_unit_path import UnitPosition, unit_position
from law_model import UnitKind


def test_node_inside_a_paragraph_lies_in_that_paragraph() -> None:
    position = unit_position("norma/cast_1/hlava_2/par_115/odst_2")

    assert position == UnitPosition(UnitKind.PARAGRAPH, "115", is_whole_unit=False)


def test_paragraph_node_is_the_whole_unit() -> None:
    position = unit_position("norma/cast_4/par_2549a")

    assert position == UnitPosition(UnitKind.PARAGRAPH, "2549a", is_whole_unit=True)


def test_article_inside_an_attachment_is_the_unit() -> None:
    position = unit_position("prilohy/priloha_1/cl_2/odst_1")

    assert position == UnitPosition(UnitKind.ARTICLE, "2", is_whole_unit=False)


def test_attachment_without_articles_is_the_unit() -> None:
    position = unit_position("prilohy/priloha_3/frag_44")

    assert position == UnitPosition(UnitKind.ATTACHMENT, "3", is_whole_unit=False)


def test_node_outside_any_unit_has_no_position() -> None:
    assert unit_position("poznamkypodcarou/ppc_1") is None
