"""Testy datového modelu nezávislého na zdroji."""

from __future__ import annotations

import pytest

from law_model import UnitKind, UnitRef


def test_unit_ref_parses_act_unit_and_number() -> None:
    assert UnitRef.parse("cz/sb/2012/89:paragraf:3080") == UnitRef(
        act_id="cz/sb/2012/89", unit=UnitKind.PARAGRAPH, number="3080"
    )


@pytest.mark.parametrize("entry", ["3080", "cz/sb/2012/89:3080", "cz/sb/2012/89:paragraf:30:80"])
def test_unit_ref_rejects_entry_without_act_unit_and_number(entry: str) -> None:
    with pytest.raises(ValueError, match="AKT:JEDNOTKA:ČÍSLO"):
        UnitRef.parse(entry)


def test_unit_ref_rejects_unknown_kind_of_unit() -> None:
    with pytest.raises(ValueError, match=r"'odstavec'.*paragraf, clanek, preambule, priloha"):
        UnitRef.parse("cz/sb/2012/89:odstavec:1")


def test_unit_ref_is_written_the_way_it_is_parsed() -> None:
    entry = "cz/sb/2012/89:paragraf:3080"

    assert str(UnitRef.parse(entry)) == entry
