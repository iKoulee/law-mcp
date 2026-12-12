"""Seznam aktů EU, které se indexují."""

from __future__ import annotations

from pathlib import Path

import pytest

from eurlex_acts import DEFAULT_ACT_LIST_FILE, ActListError, read_act_list


def write_list(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "eurlex_acts.toml"
    path.write_text(content, encoding="utf-8")
    return path


def test_act_list_gives_the_celex_numbers_in_their_order(tmp_path: Path) -> None:
    path = write_list(tmp_path, 'acts = ["32016R0679", "32014R0910"]')

    assert read_act_list(path) == ["32016R0679", "32014R0910"]


def test_act_list_refuses_a_number_that_is_not_celex_of_an_act(tmp_path: Path) -> None:
    path = write_list(tmp_path, 'acts = ["32014R0910", "910/2014"]')

    with pytest.raises(ActListError, match="910/2014"):
        read_act_list(path)


def test_act_list_refuses_an_act_listed_twice(tmp_path: Path) -> None:
    path = write_list(tmp_path, 'acts = ["32014R0910", "32016R0679", "32014R0910"]')

    with pytest.raises(ActListError, match=r"32014R0910.*dvakrát"):
        read_act_list(path)


def test_act_list_refuses_an_empty_list(tmp_path: Path) -> None:
    path = write_list(tmp_path, "acts = []")

    with pytest.raises(ActListError, match="žádný akt"):
        read_act_list(path)


@pytest.mark.parametrize(
    "content",
    ['acts = "32014R0910"', "acts = [32014]", 'akty = ["32014R0910"]', "acts = ["],
    ids=["not a list", "not a string", "no list", "invalid toml"],
)
def test_act_list_refuses_a_file_without_a_list_of_numbers(tmp_path: Path, content: str) -> None:
    path = write_list(tmp_path, content)

    with pytest.raises(ActListError, match=r"eurlex_acts\.toml"):
        read_act_list(path)


def test_act_list_of_the_repository_names_the_acts_of_the_index() -> None:
    assert "32014R0910" in read_act_list(DEFAULT_ACT_LIST_FILE)
