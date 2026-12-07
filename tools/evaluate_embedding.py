"""
Změří embedding model nad korpusem a sadou dotazů a zapíše záznam měření.

Použití (moduly ze `src/` musí být na cestě):
    PYTHONPATH=src uv run python tools/evaluate_embedding.py --model bge-m3 \\
        --license MIT --hardware "RTX 4070 12 GB, Ryzen 9 7950X3D"
    PYTHONPATH=src uv run python tools/evaluate_embedding.py --model nomic-embed-text \\
        --query-prefix "search_query: " --document-prefix "search_document: " \\
        --license Apache-2.0 --hardware "RTX 4070 12 GB, Ryzen 9 7950X3D"

Způsob hledání serveru (vektorový přes LanceDB, fulltextový, hybridní) se měří
s --search; korpus se pak zaindexuje indexerem do dočasné databáze:
    PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
        --model BAAI/bge-m3 --device cuda --search hybrid --license MIT --hardware "RTX 4070"

Záznam se zapíše do evaluation/results/<model>/ jako nový soubor.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import embedding_backends
from chunk_file import ChunkFileError
from embedding import EmbeddingBackendError, EmbeddingModel, Prefixes
from embedding_backends import BackendSettings, ModelChoice
from evaluation import (
    Benchmark,
    Evaluation,
    QueryResult,
    UnknownUnitError,
    evaluate,
    evaluate_index,
    mean_of,
)
from evaluation_corpus import CorpusError, read_corpus
from evaluation_metrics import Metrics
from evaluation_queries import QuerySetError, read_query_set
from evaluation_ranking import SearchMethod
from evaluation_record import Circumstances, Measurement, RecordExistsError, write_record
from law_search import SEARCH_METHODS

EVALUATION_ROOT = Path(__file__).resolve().parent.parent / "evaluation"
DEFAULT_CORPUS = EVALUATION_ROOT / "corpus" / "v1"
DEFAULT_QUERIES = EVALUATION_ROOT / "queries" / "v1.toml"
DEFAULT_RESULTS = EVALUATION_ROOT / "results"
DEFAULT_BACKEND = "ollama"
# Přesné vektorové hledání v paměti, bez databáze; tak se porovnávají modely.
EXACT_SEARCH = "exact"

_OVERALL_LABEL = "celkem"
_LABEL_WIDTH = 24
_MILLISECONDS = 1000


def main(argv: Sequence[str] | None = None, now: datetime | None = None) -> None:
    args = _parse_arguments(argv)
    settings = BackendSettings(ollama_host=args.ollama_host, device=args.device)
    prefixes = Prefixes(query=args.query_prefix, document=args.document_prefix)
    try:
        benchmark = Benchmark(
            corpus=read_corpus(args.corpus), query_set=read_query_set(args.queries)
        )
        _report_benchmark(benchmark)
        choice = ModelChoice(backend=args.backend, model=args.model)
        model = embedding_backends.connect(choice, settings, prefixes)
        runtime_version = embedding_backends.runtime_version(args.backend, settings)
        _report_model(model, runtime_version)
        measurement = Measurement(
            profile=model.profile,
            benchmark=benchmark,
            evaluation=_evaluate(model, benchmark, args.search),
            circumstances=Circumstances(
                measured_at=now or datetime.now(UTC),
                runtime_version=runtime_version,
                hardware=args.hardware,
                license=args.license,
            ),
        )
        record_path = write_record(args.results, measurement)
    except (
        CorpusError,
        ChunkFileError,
        QuerySetError,
        UnknownUnitError,
        EmbeddingBackendError,
        RecordExistsError,
    ) as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)

    _report_evaluation(measurement)
    print(f"Záznam: {record_path}")


def _evaluate(model: EmbeddingModel, benchmark: Benchmark, search: str) -> Evaluation:
    if search == EXACT_SEARCH:
        return evaluate(model.embedder, benchmark)
    with tempfile.TemporaryDirectory(prefix="law-evaluation-") as database:
        return evaluate_index(model, benchmark, search, Path(database))


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Změř embedding model nad korpusem a sadou dotazů a zapiš záznam měření."
    )
    parser.add_argument("--model", required=True, help="Jméno modelu v backendu")
    parser.add_argument(
        "--backend",
        choices=sorted(embedding_backends.BACKENDS),
        default=DEFAULT_BACKEND,
        help=f"Běhové prostředí modelu (výchozí: {DEFAULT_BACKEND})",
    )
    parser.add_argument(
        "--search",
        choices=[EXACT_SEARCH, *SEARCH_METHODS],
        default=EXACT_SEARCH,
        help="Přesně v paměti (výchozí), nebo způsobem hledání serveru nad dočasnou databází",
    )
    parser.add_argument("--query-prefix", default="", help="Co model čeká před dotazem")
    parser.add_argument("--document-prefix", default="", help="Co model čeká před dokumentem")
    parser.add_argument("--license", required=True, help="Licence modelu, zapíše se do záznamu")
    parser.add_argument("--hardware", required=True, help="Na čem měření běží (GPU, CPU)")
    parser.add_argument(
        "--ollama-host",
        default=embedding_backends.DEFAULT_OLLAMA_HOST,
        help=f"Adresa Ollamy (výchozí: {embedding_backends.DEFAULT_OLLAMA_HOST})",
    )
    parser.add_argument(
        "--device",
        help="Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)",
    )
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS, help="Adresář korpusu")
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES, help="Soubor dotazů")
    parser.add_argument(
        "--results", type=Path, default=DEFAULT_RESULTS, help="Kam se zapisují záznamy měření"
    )
    return parser.parse_args(argv)


def _report_benchmark(benchmark: Benchmark) -> None:
    corpus, query_set = benchmark.corpus, benchmark.query_set
    print(
        f"Korpus {corpus.version}: {len(corpus.documents)} chunků, "
        f"{len(corpus.units())} jednotek (max_chars {corpus.max_chars})"
    )
    print(f"Dotazy {query_set.version}: {len(query_set.queries)}")


def _report_model(model: EmbeddingModel, runtime_version: str) -> None:
    profile = model.profile
    print(
        f"Model: {profile.model} ({profile.backend} {runtime_version}, verze {profile.revision}), "
        f"{profile.dimensions} dimenzí, kontext {profile.context_tokens} tokenů"
    )


def _report_evaluation(measurement: Measurement) -> None:
    evaluation = measurement.evaluation
    _report_search(evaluation.search)
    _report_speed(evaluation, chunk_count=len(measurement.benchmark.corpus.documents))
    print()
    print(f"{'':{_LABEL_WIDTH}}dotazů  nDCG@10    R@1    R@5   R@10   R@20  MRR@10")
    _report_metrics(_OVERALL_LABEL, evaluation.results)
    for category, results in evaluation.by_category().items():
        _report_metrics(category.value, results)
    print()


def _report_search(search: SearchMethod) -> None:
    details = [search.similarity]
    if search.analyzer is not None:
        details.append(f"analýza {search.analyzer}")
    details.append(f"ANN index {search.ann_index}" if search.ann_index else "přesně")
    print(f"Hledání: {search.strategy} ({', '.join(details)})")


def _report_speed(evaluation: Evaluation, chunk_count: int) -> None:
    query_seconds = [result.seconds for result in evaluation.results]
    mean_query_milliseconds = sum(query_seconds) / len(query_seconds) * _MILLISECONDS
    print(f"Zkráceno na kontext modelu: {len(evaluation.truncated_chunk_ids)} chunků")
    print(
        f"Indexování: {evaluation.index_seconds:.1f} s "
        f"({chunk_count / evaluation.index_seconds:.0f} chunků/s), "
        f"dotaz průměrně {mean_query_milliseconds:.0f} ms"
    )


def _report_metrics(label: str, results: Sequence[QueryResult]) -> None:
    metrics: Metrics = mean_of(results)
    print(
        f"{label:{_LABEL_WIDTH}}{len(results):6d}  {metrics.ndcg_at_10:7.3f}"
        f" {metrics.recall_at_1:6.3f} {metrics.recall_at_5:6.3f} {metrics.recall_at_10:6.3f}"
        f" {metrics.recall_at_20:6.3f} {metrics.mrr_at_10:7.3f}"
    )


if __name__ == "__main__":
    main()
