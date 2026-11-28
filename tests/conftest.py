"""Sdílené fixtures: zákaz sítě, náhrada SPARQL endpointu nahranými odpověďmi a náhrada Ollamy."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, ClassVar, cast

import lancedb.embeddings
import pytest
from lancedb.embeddings import TextEmbeddingFunction, register

import indexer

FIXTURES = Path(__file__).parent / "fixtures"
SPARQL_FIXTURES = FIXTURES / "sparql"
CHUNK_FIXTURES = FIXTURES / "chunks"

FAKE_DIMENSIONS = 8

CITATION_QUERY = "s:citace-právního-aktu"
VERSIONS_QUERY = "s:má-znění"
FRAGMENTS_QUERY = "s:má-fragment-znění"


class FakeEndpoint:
    """Náhrada SPARQL endpointu: podle obsahu dotazu vrátí připravenou odpověď."""

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self._responses: list[tuple[str, bytes]] = []

    def respond(self, marker: str, payload: bytes) -> None:
        """Na dotaz obsahující `marker` odpoví daným tělem."""
        self._responses.insert(0, (marker, payload))

    def respond_with_rows(self, marker: str, rows: list[dict[str, str]]) -> None:
        bindings = [
            {name: {"type": "literal", "value": value} for name, value in row.items()}
            for row in rows
        ]
        self.respond(marker, json.dumps({"results": {"bindings": bindings}}).encode())

    @property
    def queries(self) -> list[str]:
        return [
            urllib.parse.parse_qs(cast(bytes, request.data).decode())["query"][0]
            for request in self.requests
        ]

    def urlopen(self, request: urllib.request.Request, timeout: float | None = None) -> io.BytesIO:
        self.requests.append(request)
        query = self.queries[-1]
        for marker, payload in self._responses:
            if marker in query:
                return io.BytesIO(payload)
        raise AssertionError(f"Nečekaný SPARQL dotaz: {query}")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Testy musí projít offline — jakýkoli pokus o spojení je chyba."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Test se pokusil o síťové spojení.")

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> FakeEndpoint:
    """Prázdný falešný endpoint; odpovědi si test připraví sám."""
    fake = FakeEndpoint()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


@pytest.fixture
def oz_endpoint(endpoint: FakeEndpoint) -> FakeEndpoint:
    """Endpoint s nahranými odpověďmi pro občanský zákoník (sb/2012/89)."""
    endpoint.respond(CITATION_QUERY, (SPARQL_FIXTURES / "oz_citation.json").read_bytes())
    endpoint.respond(VERSIONS_QUERY, (SPARQL_FIXTURES / "oz_versions.json").read_bytes())
    endpoint.respond(
        FRAGMENTS_QUERY, (SPARQL_FIXTURES / "oz_2026_fragments_excerpt.json").read_bytes()
    )
    return endpoint


def fake_vector(text: str) -> list[float]:
    """Deterministický vektor z otisku textu: stejný text dá vždy stejný vektor."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [byte / 255 - 0.5 for byte in digest[:FAKE_DIMENSIONS]]


@register("fake-hash")
class FakeEmbeddings(TextEmbeddingFunction):
    """Embedding bez modelu a bez sítě. Zaznamená každou dávku textů, kterou dostal.

    Je registrovaný v registru LanceDB, protože tabulka si jméno funkce ukládá
    do metadat a při `open_table` ji podle něj obnovuje.
    """

    embedded_batches: ClassVar[list[list[str]]] = []

    def ndims(self) -> int:
        return FAKE_DIMENSIONS

    def generate_embeddings(self, texts: Any, *args: Any, **kwargs: Any) -> list[list[float]]:
        batch = list(texts)
        FakeEmbeddings.embedded_batches.append(batch)
        return [fake_vector(text) for text in batch]


class FakeOllama:
    """Náhrada třídy `OllamaEmbeddings`: zaznamená parametry `create` a vrátí `FakeEmbeddings`."""

    def __init__(self) -> None:
        self.created_with: list[dict[str, Any]] = []
        self.connection_error: Exception | None = None

    def create(self, **parameters: Any) -> FakeEmbeddings:
        self.created_with.append(parameters)
        if self.connection_error is not None:
            raise self.connection_error
        return cast(FakeEmbeddings, FakeEmbeddings.create())

    @property
    def embedded_batches(self) -> list[list[str]]:
        return FakeEmbeddings.embedded_batches


@pytest.fixture
def fake_ollama(monkeypatch: pytest.MonkeyPatch) -> FakeOllama:
    """Ollama nahrazená deterministickým embeddingem v indexeru i v MCP serveru."""
    monkeypatch.setattr(FakeEmbeddings, "embedded_batches", [])
    fake = FakeOllama()
    monkeypatch.setattr(indexer, "OllamaEmbeddings", fake)
    monkeypatch.setattr(lancedb.embeddings, "OllamaEmbeddings", fake)
    return fake
