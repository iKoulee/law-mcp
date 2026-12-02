"""Testy encoderu nad Ollamou. Ollamu nahrazuje `FakeOllamaServer` z conftest.py."""

from __future__ import annotations

import pytest

from conftest import OLLAMA_DEFAULT_NUM_CTX, FakeOllamaServer, fake_vector
from embedding import EmbeddingBackendError, ModelFacts
from embedding_ollama import OllamaEncoder

HOST = "http://ollama:11434"
NOMIC_CONTEXT = 2048
BGE_CONTEXT = 8192


def test_encode_returns_the_vectors_of_the_named_model(ollama_server: FakeOllamaServer) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "bge-m3")

    encoding = encoder.encode(["první", "druhý"])

    assert encoding.vectors == [fake_vector("první"), fake_vector("druhý")]
    assert ollama_server.embedded == [("bge-m3:latest", ["první", "druhý"])]


def test_encode_truncates_a_text_over_the_context_and_reports_it(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "nomic-embed-text")
    long_text = "a" * (NOMIC_CONTEXT + 1)

    encoding = encoder.encode(["krátký", long_text, "malý"])

    assert encoding.truncated == frozenset({1})
    assert encoding.vectors == [
        fake_vector("krátký"),
        fake_vector(long_text[:NOMIC_CONTEXT]),
        fake_vector("malý"),
    ]


def test_encode_runs_the_model_with_its_own_context_not_the_default_of_ollama(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "bge-m3")
    text_over_the_default = "a" * (OLLAMA_DEFAULT_NUM_CTX + 1)

    encoding = encoder.encode([text_over_the_default])

    assert encoding.truncated == frozenset()
    assert encoding.vectors == [fake_vector(text_over_the_default)]


def test_encode_reports_an_unknown_model_as_a_backend_error(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "neznamy-model")

    with pytest.raises(EmbeddingBackendError, match="ollama pull neznamy-model"):
        encoder.encode(["text"])


def test_encode_reports_an_unreachable_ollama_as_a_backend_error(
    ollama_server: FakeOllamaServer,
) -> None:
    ollama_server.connection_error = ConnectionError("Connection refused")
    encoder = OllamaEncoder(ollama_server.client(HOST), "bge-m3")

    with pytest.raises(EmbeddingBackendError, match=r"Ollama neodpovídá.*Connection refused"):
        encoder.encode(["text"])


def test_describe_gives_the_listed_name_the_digest_and_the_context_of_the_model(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "nomic-embed-text")

    assert encoder.describe() == ModelFacts(
        model="nomic-embed-text:latest", revision="sha256:nomic", context_tokens=NOMIC_CONTEXT
    )


def test_describe_gives_the_context_of_the_model_even_when_ollama_defaults_to_less(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "bge-m3")

    assert encoder.describe().context_tokens == BGE_CONTEXT


def test_describe_reports_a_model_missing_in_ollama_as_a_backend_error(
    ollama_server: FakeOllamaServer,
) -> None:
    encoder = OllamaEncoder(ollama_server.client(HOST), "neznamy-model")

    with pytest.raises(EmbeddingBackendError, match="ollama pull neznamy-model"):
        encoder.describe()
