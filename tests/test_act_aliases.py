"""Testy souboru aliasů aktů: zkratky a ustálené názvy, podle kterých server akt najde."""

from __future__ import annotations

from pathlib import Path

import pytest

from act_aliases import AliasError, read_aliases


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "aliases.toml"


def test_aliases_are_read_by_act(path: Path) -> None:
    path.write_text('"cz/sb/2012/89" = ["OZ", "NOZ"]\n', encoding="utf-8")

    assert read_aliases(path) == {"cz/sb/2012/89": ["OZ", "NOZ"]}


@pytest.mark.parametrize(
    "entry",
    ['"cz/sb/2012/89" = "OZ"', '"cz/sb/2012/89" = ["OZ", 1]', '"cz/sb/2012/89" = ["OZ", " "]'],
    ids=["not a list", "not a string", "blank"],
)
def test_entry_that_is_not_a_list_of_names_is_refused(path: Path, entry: str) -> None:
    path.write_text(entry, encoding="utf-8")

    with pytest.raises(AliasError, match=r"aliases\.toml: cz/sb/2012/89"):
        read_aliases(path)


def test_alias_of_two_acts_is_refused_regardless_of_case_and_diacritics(path: Path) -> None:
    path.write_text('"cz/sb/2012/89" = ["OZ"]\n"cz/sb/1964/40" = ["oz"]\n', encoding="utf-8")

    with pytest.raises(AliasError, match="alias „oz“ má akt cz/sb/2012/89 i cz/sb/1964/40"):
        read_aliases(path)


def test_file_that_is_not_toml_is_refused(path: Path) -> None:
    path.write_text("cz/sb/2012/89 = OZ", encoding="utf-8")

    with pytest.raises(AliasError, match=r"aliases\.toml není platný TOML"):
        read_aliases(path)
