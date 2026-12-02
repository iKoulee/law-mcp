"""Záznam jednoho měření modelu: strojově čitelný soubor, který se už nepřepisuje.

Záznam leží v `<kořen>/<model>/<čas>__<backend>__<revize>.json`. Nese všechno,
podle čeho jde měření zpětně doložit a zopakovat, a u každého dotazu jeho první
výsledky, aby šly metriky přepočítat bez nového embeddingu.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from embedding import EmbeddingProfile
from evaluation import Benchmark, Evaluation, QueryResult, mean_of

RECORD_VERSION = 1
_TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_REVISION_LENGTH = 12
_UNSAFE_IN_FILE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

type Record = dict[str, Any]


class RecordExistsError(FileExistsError):
    """Záznam se stejným jménem už existuje; starší měření se nepřepisují."""


@dataclass(frozen=True)
class Circumstances:
    """Co o měření neví model ani vyhodnocení: kdy, na čem a pod jakou licencí."""

    measured_at: datetime  # s časovou zónou; do jména souboru jde v UTC
    runtime_version: str
    hardware: str
    license: str


@dataclass(frozen=True)
class Measurement:
    profile: EmbeddingProfile
    benchmark: Benchmark
    evaluation: Evaluation
    circumstances: Circumstances


def write_record(results_root: Path, measurement: Measurement) -> Path:
    """Zapíše záznam jako nový soubor a vrátí jeho cestu."""
    path = results_root / _file_name(measurement)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = json.dumps(_record(measurement), ensure_ascii=False, indent=2)
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(document)
    except FileExistsError as error:
        raise RecordExistsError(f"Záznam {path} už existuje a nepřepisuje se.") from error
    return path


def _file_name(measurement: Measurement) -> Path:
    profile, measured_at = measurement.profile, measurement.circumstances.measured_at
    timestamp = measured_at.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)
    revision = _safe(profile.revision)[:_REVISION_LENGTH]
    return Path(_safe(profile.model)) / f"{timestamp}__{_safe(profile.backend)}__{revision}.json"


def _safe(name: str) -> str:
    return _UNSAFE_IN_FILE_NAME.sub("-", name)


def _record(measurement: Measurement) -> Record:
    profile, circumstances = measurement.profile, measurement.circumstances
    evaluation = measurement.evaluation
    return {
        "record_version": RECORD_VERSION,
        "measured_at": circumstances.measured_at.isoformat(),
        "model": asdict(profile) | {"license": circumstances.license},
        "runtime": {"name": profile.backend, "version": circumstances.runtime_version},
        "hardware": circumstances.hardware,
        "corpus": _corpus(measurement),
        "queries": _queries(measurement.benchmark),
        "search": asdict(evaluation.search),
        "speed": _speed(measurement),
        "metrics": {
            "overall": asdict(evaluation.overall()),
            "by_category": {
                category.value: {"query_count": len(results)} | asdict(mean_of(results))
                for category, results in evaluation.by_category().items()
            },
        },
        "results": [_result(result) for result in evaluation.results],
    }


def _corpus(measurement: Measurement) -> Record:
    corpus = measurement.benchmark.corpus
    return {
        "version": corpus.version,
        "max_chars": corpus.max_chars,
        "chunk_count": len(corpus.documents),
        "unit_count": len(corpus.units()),
        "truncated_chunk_ids": list(measurement.evaluation.truncated_chunk_ids),
        "files": [asdict(file) for file in corpus.files],
    }


def _queries(benchmark: Benchmark) -> Record:
    query_set = benchmark.query_set
    return {
        "version": query_set.version,
        "sha256": query_set.sha256,
        "count": len(query_set.queries),
    }


def _speed(measurement: Measurement) -> Record:
    evaluation = measurement.evaluation
    chunk_count = len(measurement.benchmark.corpus.documents)
    query_seconds = [result.seconds for result in evaluation.results]
    return {
        "index_seconds": evaluation.index_seconds,
        "chunks_per_second": chunk_count / evaluation.index_seconds,
        "mean_query_seconds": sum(query_seconds) / len(query_seconds),
    }


def _result(result: QueryResult) -> Record:
    query = result.query
    return {
        "id": query.id,
        "category": query.category.value,
        "text": query.text,
        "relevant": sorted(str(unit) for unit in query.relevant),
        "seconds": result.seconds,
        "metrics": asdict(result.metrics),
        "top": [
            {"unit": str(ranked.unit), "score": ranked.score, "chunk_id": ranked.chunk_id}
            for ranked in result.ranking
        ],
    }
