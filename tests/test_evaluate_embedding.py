"""Testy CLI pro měření modelu. Ollamu nahrazuje `FakeOllamaServer`."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import evaluate_embedding
from conftest import FakeOllamaServer, FakeSentenceTransformers, corpus_chunk, write_corpus

MEASURED_AT = datetime(2026, 12, 1, 3, 40, 5, tzinfo=UTC)
LEASE = corpus_chunk("2235", "Nájemní smlouvou se pronajímatel zavazuje přenechat byt k nájmu.")
PURCHASE = corpus_chunk("2079", "Kupní smlouvou se prodávající zavazuje odevzdat věc.")
QUERIES = """
version = "v1"

[[query]]
id = "oz-najem"
category = "lay"
text = "nájem bytu"
relevant = ["cz/sb/2012/89:paragraf:2235"]
"""


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Adresář s malým korpusem a sadou dotazů; záznamy měření se zapisují do `results/`."""
    write_corpus(tmp_path / "corpus", [LEASE, PURCHASE])
    (tmp_path / "queries.toml").write_text(QUERIES, encoding="utf-8")
    return tmp_path


def run_cli(workspace: Path, *arguments: str) -> None:
    evaluate_embedding.main(
        [
            "--corpus",
            str(workspace / "corpus"),
            "--queries",
            str(workspace / "queries.toml"),
            "--results",
            str(workspace / "results"),
            "--license",
            "MIT",
            "--hardware",
            "RTX 4070 12 GB",
            *arguments,
        ],
        now=MEASURED_AT,
    )


def records(workspace: Path) -> list[dict[str, Any]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((workspace / "results").rglob("*.json"))
    ]


def test_cli_files_the_record_under_the_measured_model(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    run_cli(workspace, "--model", "bge-m3")

    assert [path.relative_to(workspace) for path in (workspace / "results").rglob("*.json")] == [
        Path("results/bge-m3-latest/20261201T034005Z__ollama__sha256-bge.json")
    ]


def test_cli_records_the_license_the_hardware_and_the_runtime_version(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    ollama_server.version = "0.33.2"

    run_cli(workspace, "--model", "bge-m3")

    (record,) = records(workspace)
    assert record["model"]["license"] == "MIT"
    assert record["hardware"] == "RTX 4070 12 GB"
    assert record["runtime"] == {"name": "ollama", "version": "0.33.2"}


def test_cli_measures_the_model_with_the_given_prefixes(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    run_cli(
        workspace,
        "--model",
        "nomic-embed-text",
        "--query-prefix",
        "search_query: ",
        "--document-prefix",
        "search_document: ",
    )

    (record,) = records(workspace)
    assert record["model"]["query_prefix"] == "search_query: "
    assert ollama_server.embedded_batches[-1] == ["search_query: nájem bytu"]
    assert ollama_server.embedded_batches[-2][0] == f"search_document: {LEASE['embed_text']}"


def test_cli_searches_exactly_in_memory_by_default(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    run_cli(workspace, "--model", "bge-m3")

    (record,) = records(workspace)
    assert (record["search"]["strategy"], record["search"]["exact"]) == ("vector", True)


def test_cli_measures_the_given_search_method_of_the_server(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    run_cli(workspace, "--model", "bge-m3", "--search", "fulltext")

    (record,) = records(workspace)
    assert record["search"]["strategy"] == "fulltext"
    assert record["results"][0]["top"][0]["unit"] == "cz/sb/2012/89:paragraf:2235"


def test_cli_prints_how_the_units_were_searched(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(workspace, "--model", "bge-m3", "--search", "hybrid")

    assert "Hledání: hybrid (rrf, analýza cs-light-1, ANN index IvfSq)" in capsys.readouterr().out


def test_cli_reaches_ollama_at_the_given_host(
    ollama_server: FakeOllamaServer, workspace: Path
) -> None:
    run_cli(workspace, "--model", "bge-m3", "--ollama-host", "http://gpu:11434")

    assert ollama_server.hosts == ["http://gpu:11434"]


def test_cli_prints_the_metrics_and_where_the_record_is(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(workspace, "--model", "bge-m3")

    printed = capsys.readouterr().out
    assert "Korpus v1: 2 chunků, 2 jednotek" in printed
    assert "Model: bge-m3:latest" in printed
    assert "celkem" in printed
    assert "lay" in printed
    assert "Záznam: " in printed
    assert "20261201T034005Z__ollama__sha256-bge.json" in printed


def test_cli_exits_with_error_for_a_model_ollama_does_not_know(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_cli(workspace, "--model", "neznamy-model")

    assert exit_info.value.code == 1
    assert "Chyba: Ollama nezná model neznamy-model" in capsys.readouterr().err
    assert records(workspace) == []


def test_cli_exits_with_error_when_a_query_expects_a_unit_outside_the_corpus(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "queries.toml").write_text(QUERIES.replace("2235", "9999"), encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(workspace, "--model", "bge-m3")

    assert exit_info.value.code == 1
    assert "oz-najem: cz/sb/2012/89:paragraf:9999" in capsys.readouterr().err
    assert records(workspace) == []


def test_cli_exits_with_error_for_a_directory_that_is_not_a_corpus(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "corpus" / "corpus.toml").unlink()

    with pytest.raises(SystemExit) as exit_info:
        run_cli(workspace, "--model", "bge-m3")

    assert exit_info.value.code == 1
    assert "Chyba: V " in capsys.readouterr().err


def test_cli_refuses_to_measure_twice_into_the_same_record(
    ollama_server: FakeOllamaServer, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(workspace, "--model", "bge-m3")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(workspace, "--model", "bge-m3")

    assert exit_info.value.code == 1
    assert "už existuje a nepřepisuje se" in capsys.readouterr().err


def test_cli_measures_a_model_in_the_process_on_the_given_device(
    sentence_transformers: FakeSentenceTransformers, workspace: Path
) -> None:
    run_cli(
        workspace,
        "--backend",
        "sentence-transformers",
        "--model",
        "BAAI/bge-m3",
        "--device",
        "cpu",
    )

    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cpu")]
    (record,) = records(workspace)
    assert record["runtime"]["name"] == "sentence-transformers"
