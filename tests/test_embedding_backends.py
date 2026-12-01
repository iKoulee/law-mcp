"""Testy připojení modelu podle jména backendu. Ollamu nahrazuje `FakeOllamaServer`."""

from __future__ import annotations

from dataclasses import replace

import pytest

from conftest import FAKE_DIMENSIONS, FakeOllamaServer
from embedding import EmbeddingBackendError, EmbeddingProfile, Prefixes
from embedding_backends import BackendSettings, connect, reopen, runtime_version

SETTINGS = BackendSettings(ollama_host="http://ollama:11434")
BGE_PROFILE = EmbeddingProfile(
    backend="ollama",
    model="bge-m3:latest",
    revision="sha256:bge",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)


def test_connect_describes_the_model_by_its_profile(ollama_server: FakeOllamaServer) -> None:
    model = connect("ollama", "bge-m3", SETTINGS)

    assert model.profile == BGE_PROFILE


def test_connect_reaches_ollama_at_the_configured_host(ollama_server: FakeOllamaServer) -> None:
    connect("ollama", "bge-m3", SETTINGS)

    assert ollama_server.hosts == ["http://ollama:11434"]


def test_connected_model_embeds_documents_with_the_named_model(
    ollama_server: FakeOllamaServer,
) -> None:
    model = connect("ollama", "bge-m3", SETTINGS)

    model.embedder.embed_documents(["Kupní smlouva"])

    assert ollama_server.embedded[-1] == ("bge-m3:latest", ["Kupní smlouva"])


def test_connect_records_the_prefixes_in_the_profile(ollama_server: FakeOllamaServer) -> None:
    model = connect("ollama", "bge-m3", SETTINGS, Prefixes(query="query: ", document="passage: "))

    assert model.profile == replace(
        BGE_PROFILE, query_prefix="query: ", document_prefix="passage: "
    )


def test_connected_model_embeds_with_its_prefixes(ollama_server: FakeOllamaServer) -> None:
    model = connect("ollama", "bge-m3", SETTINGS, Prefixes(query="query: ", document="passage: "))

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
        connect("faiss", "bge-m3", SETTINGS)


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
