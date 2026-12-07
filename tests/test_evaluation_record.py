"""Testy záznamu měření: co nese a že se zapisuje jen jako nový soubor."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from conftest import CORPUS_OZ_FILE, TopicEncoder, corpus_chunk, write_corpus
from embedding import EmbeddingProfile, PrefixingEmbedder
from evaluation import Benchmark, evaluate
from evaluation_corpus import read_corpus
from evaluation_queries import Query, QueryCategory, QuerySet
from evaluation_record import Circumstances, Measurement, RecordExistsError, write_record
from law_model import UnitKind, UnitRef

LEASE = corpus_chunk("2235", "Nájemní smlouvou se pronajímatel zavazuje přenechat byt k nájmu.")
PURCHASE = corpus_chunk("2079", "Kupní smlouvou se prodávající zavazuje, kupující zaplatí kupní.")
LEASE_UNIT = UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "2235")
LEASE_QUERY = Query(
    id="oz-najem", category=QueryCategory.LAY, text="nájem bytu", relevant=frozenset({LEASE_UNIT})
)
PROFILE = EmbeddingProfile(
    backend="ollama",
    model="nomic-embed-text:latest",
    revision="0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f",
    dimensions=4,
    context_tokens=2048,
    query_prefix="search_query: ",
    document_prefix="search_document: ",
)
CIRCUMSTANCES = Circumstances(
    measured_at=datetime(2026, 12, 1, 3, 40, 5, tzinfo=UTC),
    runtime_version="0.33.2",
    hardware="RTX 4070 12 GB",
    license="Apache-2.0",
)


def measurement(directory: Path, context_chars: int | None = None) -> Measurement:
    corpus = read_corpus(write_corpus(directory / "corpus", [LEASE, PURCHASE]))
    benchmark = Benchmark(
        corpus=corpus, query_set=QuerySet(version="v1", sha256="otisk", queries=(LEASE_QUERY,))
    )
    ticks = iter(range(0, 100, 4))
    evaluation = evaluate(
        PrefixingEmbedder(TopicEncoder(context_chars)), benchmark, clock=lambda: next(ticks)
    )
    return Measurement(
        profile=PROFILE, benchmark=benchmark, evaluation=evaluation, circumstances=CIRCUMSTANCES
    )


def written(directory: Path, context_chars: int | None = None) -> dict[str, Any]:
    path = write_record(directory / "results", measurement(directory, context_chars))
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def test_record_is_filed_under_the_model_by_time_backend_and_revision(tmp_path: Path) -> None:
    path = write_record(tmp_path / "results", measurement(tmp_path))

    assert path == (
        tmp_path
        / "results"
        / "nomic-embed-text-latest"
        / "20261201T034005Z__ollama__0a109f422b47.json"
    )


def test_record_is_never_written_over_an_existing_one(tmp_path: Path) -> None:
    first = write_record(tmp_path / "results", measurement(tmp_path))
    kept = first.read_text(encoding="utf-8")

    with pytest.raises(RecordExistsError, match="20261201T034005Z__ollama__0a109f422b47"):
        write_record(tmp_path / "results", measurement(tmp_path))

    assert first.read_text(encoding="utf-8") == kept


def test_record_names_the_model_its_revision_prefixes_and_license(tmp_path: Path) -> None:
    assert written(tmp_path)["model"] == {
        "backend": "ollama",
        "model": "nomic-embed-text:latest",
        "revision": PROFILE.revision,
        "dimensions": 4,
        "context_tokens": 2048,
        "query_prefix": "search_query: ",
        "document_prefix": "search_document: ",
        "license": "Apache-2.0",
    }


def test_record_names_the_runtime_the_hardware_and_the_time(tmp_path: Path) -> None:
    record = written(tmp_path)

    assert record["runtime"] == {"name": "ollama", "version": "0.33.2"}
    assert record["hardware"] == "RTX 4070 12 GB"
    assert record["measured_at"] == "2026-12-01T03:40:05+00:00"


def test_record_describes_the_corpus_and_what_the_model_truncated(tmp_path: Path) -> None:
    corpus = written(tmp_path, context_chars=70)["corpus"]

    assert corpus["version"] == "v1"
    assert corpus["max_chars"] == 8000
    assert (corpus["chunk_count"], corpus["unit_count"]) == (2, 2)
    assert corpus["truncated_chunk_ids"] == [LEASE["id"]]
    assert [
        (file["name"], file["version_id"], file["retrieved_on"]) for file in corpus["files"]
    ] == [(CORPUS_OZ_FILE, "cz/sb/2012/89/2026-01-01", "2026-11-27")]


def test_record_names_the_query_set_by_version_and_hash(tmp_path: Path) -> None:
    assert written(tmp_path)["queries"] == {"version": "v1", "sha256": "otisk", "count": 1}


def test_record_carries_the_speed_of_indexing_and_querying(tmp_path: Path) -> None:
    assert written(tmp_path)["speed"] == {
        "index_seconds": 4,
        "chunks_per_second": 0.5,
        "mean_query_seconds": 4,
    }


def test_record_carries_the_metrics_overall_and_by_category(tmp_path: Path) -> None:
    metrics = written(tmp_path)["metrics"]

    assert metrics["overall"]["ndcg_at_10"] == 1.0
    assert metrics["by_category"] == {"lay": {"query_count": 1} | metrics["overall"]}


def test_record_carries_the_result_of_every_query(tmp_path: Path) -> None:
    (result,) = written(tmp_path)["results"]

    assert result | {"top": [], "metrics": {}} == {
        "id": "oz-najem",
        "category": "lay",
        "text": "nájem bytu",
        "relevant": ["cz/sb/2012/89:paragraf:2235"],
        "seconds": 4,
        "metrics": {},
        "top": [],
    }
    assert result["metrics"]["recall_at_1"] == 1.0
    assert [(ranked["unit"], ranked["chunk_id"]) for ranked in result["top"]] == [
        ("cz/sb/2012/89:paragraf:2235", LEASE["id"]),
        ("cz/sb/2012/89:paragraf:2079", PURCHASE["id"]),
    ]
    assert result["top"][0]["score"] == pytest.approx(1.0, abs=1e-3)


def test_record_of_a_model_from_a_hub_is_filed_without_path_separators(tmp_path: Path) -> None:
    hub_model = replace(
        measurement(tmp_path),
        profile=replace(PROFILE, backend="sentence-transformers", model="BAAI/bge-m3"),
    )

    path = write_record(tmp_path / "results", hub_model)

    assert path.parent == tmp_path / "results" / "BAAI-bge-m3"


def test_record_names_how_the_units_were_searched(tmp_path: Path) -> None:
    assert written(tmp_path)["search"] == {
        "strategy": "vector",
        "similarity": "cosine",
        "exact": True,
        "analyzer": None,
        "ann_index": None,
    }
