"""Charakterizační testy nástroje pro porovnání dvou souborů s chunky."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import compare_chunks
from compare_chunks import first_difference, load, normalize


def chunk(number: str, text: str, heading: str = "", breadcrumb: str = "") -> dict[str, Any]:
    return {"number": number, "text": text, "heading": heading, "breadcrumb": breadcrumb}


def write_chunks(path: Path, chunks: list[dict[str, Any]]) -> Path:
    path.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    return path


def run_cli(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr("sys.argv", ["compare_chunks.py", *arguments])
    compare_chunks.main()


def test_normalize_collapses_all_whitespace_to_single_spaces() -> None:
    assert normalize("  (1) Každý\n\n(2)\tNikdo\xa0nesmí  ") == "(1) Každý (2) Nikdo nesmí"


def test_first_difference_shows_both_sides_around_the_first_change() -> None:
    report = first_difference("Kupující zaplatí cenu.", "Kupující zaplatí kupní cenu.")

    assert report == (
        "      staré: …Kupující zaplatí cenu.…\n      nové:  …Kupující zaplatí kupní cenu.…"
    )


def test_first_difference_limits_context_before_the_change() -> None:
    report = first_difference("a" * 100 + "X", "a" * 100 + "Y")

    assert report == f"      staré: …{'a' * 60}X…\n      nové:  …{'a' * 60}Y…"


def test_first_difference_truncates_long_excerpts() -> None:
    old_line, _ = first_difference("stejné" + "x" * 1000, "stejné").split("\n")

    assert old_line == f"      staré: …stejné{'x' * 234}…"


def test_first_difference_of_identical_texts_is_empty() -> None:
    assert first_difference("stejné", "stejné") == ""


def test_load_reads_chunks_of_a_file_with_act_and_version(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    document = {"format_version": 2, "act": {}, "version": {}, "chunks": [chunk("1", "první")]}
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    assert list(load(path)) == ["1"]


def test_load_indexes_chunks_by_paragraph_number(tmp_path: Path) -> None:
    path = write_chunks(tmp_path / "a.json", [chunk("1", "první"), chunk("2", "druhý")])

    assert list(load(path)) == ["1", "2"]


def test_load_reports_duplicate_paragraph_and_keeps_the_last(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_chunks(tmp_path / "a.json", [chunk("1", "první"), chunk("1", "druhý")])

    loaded = load(path)

    assert loaded["1"]["text"] == "druhý"
    assert "! a.json: duplicitní § 1" in capsys.readouterr().out


def test_load_joins_parts_of_a_split_paragraph_into_one_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parts = [
        chunk("5", "(1) první") | {"part": 1, "part_count": 2},
        chunk("5", "(2) druhý") | {"part": 2, "part_count": 2},
    ]
    path = write_chunks(tmp_path / "a.json", parts)

    loaded = load(path)

    assert loaded["5"]["text"] == "(1) první\n(2) druhý"
    assert "duplicitní" not in capsys.readouterr().out


def test_cli_reports_counts_and_paragraphs_missing_on_either_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = write_chunks(tmp_path / "old.json", [chunk("1", "a"), chunk("2", "b")])
    new = write_chunks(tmp_path / "new.json", [chunk("2", "b"), chunk("3", "c")])

    run_cli(monkeypatch, str(old), str(new))

    printed = capsys.readouterr().out
    assert "Staré: 2 §   Nové: 2 §   Společné: 1" in printed
    assert "Jen ve starém (1): 1" in printed
    assert "Jen v novém (1): 3" in printed


def test_cli_ignores_whitespace_only_differences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = write_chunks(tmp_path / "old.json", [chunk("1", "(1) Text\n(2) Další")])
    new = write_chunks(tmp_path / "new.json", [chunk("1", "(1) Text (2)  Další")])

    run_cli(monkeypatch, str(old), str(new))

    printed = capsys.readouterr().out
    assert "Text shodný:       1 / 1" in printed
    assert "Rozdíly v textu" not in printed


def test_cli_lists_text_heading_and_breadcrumb_differences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = write_chunks(tmp_path / "old.json", [chunk("5", "Text. Podpis", "", "Oddíl 1")])
    new = write_chunks(tmp_path / "new.json", [chunk("5", "Text.", "Nadpis", "Díl 1 > Oddíl 1")])

    run_cli(monkeypatch, str(old), str(new))

    printed = capsys.readouterr().out
    assert "Text shodný:       0 / 1" in printed
    assert "Nadpis shodný:     0 / 1" in printed
    assert "Breadcrumb shodný: 0 / 1" in printed
    assert "§ 5  (shoda 58.8%, 12 → 5 znaků)" in printed
    assert "--- Rozdíly v nadpisu (1) ---\n  § 5\n      staré: ''\n      nové:  'Nadpis'" in printed
    assert "staré: 'Oddíl 1'\n      nové:  'Díl 1 > Oddíl 1'" in printed


def test_cli_shows_at_most_the_requested_number_of_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    numbers = ["1", "2", "3"]
    old = write_chunks(tmp_path / "old.json", [chunk(n, "starý", "Starý nadpis") for n in numbers])
    new = write_chunks(tmp_path / "new.json", [chunk(n, "nový", "Nový nadpis") for n in numbers])

    run_cli(monkeypatch, str(old), str(new), "--examples", "2")

    printed = capsys.readouterr().out
    assert "--- Rozdíly v textu (3) ---" in printed
    assert printed.count("(shoda ") == 2
    assert "--- Rozdíly v nadpisu (3) ---" in printed
    assert printed.count("'Nový nadpis'") == 2
