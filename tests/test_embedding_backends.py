"""Testy připojení modelu podle jména backendu. Ollamu nahrazuje `FakeOllamaServer`."""

from __future__ import annotations

from dataclasses import replace

import pytest

from conftest import (
    FAKE_DIMENSIONS,
    FakeOllamaServer,
    FakeOnnxLibraries,
    FakeSentenceTransformers,
)
from embedding import EmbeddingBackendError, EmbeddingProfile, Prefixes
from embedding_backends import (
    BackendSettings,
    ModelChoice,
    connect,
    reopen,
    runtime_version,
)

SETTINGS = BackendSettings(ollama_host="http://ollama:11434")
BGE_PROFILE = EmbeddingProfile(
    backend="ollama",
    model="bge-m3:latest",
    revision="sha256:bge",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)


def test_connect_describes_the_model_by_its_profile(ollama_server: FakeOllamaServer) -> None:
    model = connect(ModelChoice("ollama", "bge-m3"), SETTINGS)

    assert model.profile == BGE_PROFILE


def test_connect_reaches_ollama_at_the_configured_host(ollama_server: FakeOllamaServer) -> None:
    connect(ModelChoice("ollama", "bge-m3"), SETTINGS)

    assert ollama_server.hosts == ["http://ollama:11434"]


def test_connected_model_embeds_documents_with_the_named_model(
    ollama_server: FakeOllamaServer,
) -> None:
    model = connect(ModelChoice("ollama", "bge-m3"), SETTINGS)

    model.embedder.embed_documents(["Kupní smlouva"])

    assert ollama_server.embedded[-1] == ("bge-m3:latest", ["Kupní smlouva"])


def test_connect_records_the_prefixes_in_the_profile(ollama_server: FakeOllamaServer) -> None:
    model = connect(
        ModelChoice("ollama", "bge-m3"), SETTINGS, Prefixes(query="query: ", document="passage: ")
    )

    assert model.profile == replace(
        BGE_PROFILE, query_prefix="query: ", document_prefix="passage: "
    )


def test_connected_model_embeds_with_its_prefixes(ollama_server: FakeOllamaServer) -> None:
    model = connect(
        ModelChoice("ollama", "bge-m3"), SETTINGS, Prefixes(query="query: ", document="passage: ")
    )

    model.embedder.embed_documents(["Kupní smlouva"])
    model.embedder.embed_query("koupě")

    assert ollama_server.embedded_batches[-2:] == [["passage: Kupní smlouva"], ["query: koupě"]]


def test_runtime_version_names_the_runtime_and_its_version(
    ollama_server: FakeOllamaServer,
) -> None:
    ollama_server.version = "0.33.2"

    assert runtime_version("ollama", SETTINGS) == "0.33.2"
    assert ollama_server.version_requests == ["http://ollama:11434/api/version"]


def test_runtime_version_of_an_unknown_backend_is_refused() -> None:
    with pytest.raises(EmbeddingBackendError, match="Neznámý backend 'faiss'"):
        runtime_version("faiss", SETTINGS)


def test_runtime_version_reports_an_unreachable_runtime(
    ollama_server: FakeOllamaServer,
) -> None:
    ollama_server.connection_error = ConnectionError("spojení odmítnuto")

    with pytest.raises(EmbeddingBackendError, match="Ollama neodpovídá: spojení odmítnuto"):
        runtime_version("ollama", SETTINGS)


def test_connect_names_the_known_backends_when_the_backend_is_unknown() -> None:
    with pytest.raises(EmbeddingBackendError, match=r"Neznámý backend 'faiss'.*ollama"):
        connect(ModelChoice("faiss", "bge-m3"), SETTINGS)


def test_reopen_embeds_a_query_with_the_prefix_of_the_profile(
    ollama_server: FakeOllamaServer,
) -> None:
    profile = replace(BGE_PROFILE, query_prefix="query: ")

    reopen(profile, SETTINGS).embed_query("promlčení")

    assert ollama_server.embedded == [("bge-m3:latest", ["query: promlčení"])]


def test_reopen_refuses_a_model_that_changed_since_the_vectors_were_made(
    ollama_server: FakeOllamaServer,
) -> None:
    built_with = replace(BGE_PROFILE, revision="sha256:starsi")

    with pytest.raises(EmbeddingBackendError, match=r"sha256:starsi.*sha256:bge"):
        reopen(built_with, SETTINGS)


def test_connect_loads_a_sentence_transformers_model_into_the_process(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    model = connect(
        ModelChoice("sentence-transformers", "BAAI/bge-m3"), BackendSettings(device="cpu")
    )

    assert model.profile == EmbeddingProfile(
        backend="sentence-transformers",
        model="BAAI/bge-m3",
        revision="5617a9f61b028005a4858fdac845db406aefb181",
        dimensions=FAKE_DIMENSIONS,
        context_tokens=8192,
    )
    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cpu")]


def test_runtime_version_of_sentence_transformers_names_the_library(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    sentence_transformers.version = "6.3.0"
    sentence_transformers.torch_version = "2.15.0"

    assert runtime_version("sentence-transformers", SETTINGS) == "6.3.0 (torch 2.15.0)"


def test_reopen_loads_the_sentence_transformers_model_in_the_revision_of_the_profile(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    older_commit = "0123456789abcdef0123456789abcdef01234567"
    built_with = EmbeddingProfile(
        backend="sentence-transformers",
        model="BAAI/bge-m3",
        revision=older_commit,
        dimensions=FAKE_DIMENSIONS,
        context_tokens=8192,
    )

    reopen(built_with, SETTINGS)

    assert sentence_transformers.loaded_revisions == [older_commit]


def test_connect_loads_an_onnx_model_into_the_process(onnx_libraries: FakeOnnxLibraries) -> None:
    model = connect(ModelChoice("onnx", "BAAI/bge-m3"), BackendSettings(device="cpu"))

    assert model.profile == EmbeddingProfile(
        backend="onnx",
        model="BAAI/bge-m3",
        revision="5617a9f61b028005a4858fdac845db406aefb181",
        dimensions=FAKE_DIMENSIONS,
        context_tokens=8192,
    )


def test_runtime_version_of_onnx_names_onnx_runtime(onnx_libraries: FakeOnnxLibraries) -> None:
    onnx_libraries.version = "1.32.0"

    assert runtime_version("onnx", SETTINGS) == "1.32.0"


def test_reopen_loads_the_onnx_model_in_the_revision_of_the_profile(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    older_commit = "0123456789abcdef0123456789abcdef01234567"
    built_with = EmbeddingProfile(
        backend="onnx",
        model="BAAI/bge-m3",
        revision=older_commit,
        dimensions=FAKE_DIMENSIONS,
        context_tokens=8192,
    )

    reopen(built_with, SETTINGS)

    older_graph = onnx_libraries.snapshot.parent / older_commit / "onnx" / "model.onnx"
    assert [path for path, _ in onnx_libraries.sessions] == [str(older_graph)]


def test_connect_loads_the_model_in_the_chosen_revision(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    older_commit = "0123456789abcdef0123456789abcdef01234567"
    choice = ModelChoice("sentence-transformers", "BAAI/bge-m3", revision=older_commit)

    model = connect(choice, BackendSettings(device="cpu"))

    assert model.profile.revision == older_commit
    assert sentence_transformers.loaded_revisions == [older_commit]
