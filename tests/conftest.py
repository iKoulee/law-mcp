"""Sdílené fixtures: zákaz sítě, náhrada SPARQL endpointu nahranými odpověďmi a náhrada Ollamy."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, ClassVar, cast

import lancedb.embeddings
import pytest
from lancedb.embeddings import TextEmbeddingFunction, register

import indexer
from esbirka_catalog import EsbirkaCatalog
from esbirka_model import Fragment, HierKey, Version, act_version
from esbirka_sparql import Row, rows_from_results
from law_model import Act, ActVersion

FIXTURES = Path(__file__).parent / "fixtures"
SPARQL_FIXTURES = FIXTURES / "sparql"
CHUNK_FIXTURES = FIXTURES / "chunks"

FAKE_DIMENSIONS = 8

CITATION_QUERY = "s:citace-právního-aktu"
VERSIONS_QUERY = "s:má-znění"
FRAGMENTS_QUERY = "s:má-fragment-znění"

OZ = "sb/2012/89"
OZ_IRI = "https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2012/89"
OZ_2026 = Version(iri=f"{OZ_IRI}/2026-01-01", valid_from="2026-01-01", valid_to="2026-12-31")
TODAY = date(2026, 11, 27)
OZ_ACT = Act(
    act_id="cz/sb/2012/89",
    source_system="esbirka",
    source_key=OZ,
    source_iri=OZ_IRI,
    jurisdiction="cz",
    collection="sb",
    year=2012,
    number="89",
    citation="89/2012 Sb.",
)
OZ_ACT_VERSION: ActVersion = act_version(OZ_2026, TODAY)


def hier_key(hierarchy: str) -> HierKey:
    return tuple((int(level),) for level in hierarchy.strip("/").split("/") if level)


def fragment(
    hierarchy: str,
    kind: str,
    text: str = "",
    *,
    fragment_id: int = 0,
    path: str | None = None,
    footnote_refs: tuple[str, ...] = (),
    header_lines: int = 0,
) -> Fragment:
    """Ručně postavený fragment pro testy skládání.

    Bez zadané cesty dostane cestu odvozenou z hierarchie, protože cesta uzlu
    je ve znění jedinečná a identifikuje chunk.
    """
    return Fragment(
        path=path if path is not None else f"/uzel{hierarchy.rstrip('/')}",
        key=hier_key(hierarchy),
        kind=kind,
        fragment_id=fragment_id,
        citation="",
        text=text,
        footnote_refs=footnote_refs,
        header_lines=header_lines,
    )


class FakeEndpoint:
    """Náhrada HTTP SPARQL endpointu pro testy `HttpSparqlClient`."""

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
    """Falešný HTTP endpoint místo `urllib.request.urlopen`; odpovědi si test připraví sám."""
    fake = FakeEndpoint()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


class FakeSparqlClient:
    """Náhrada SPARQL klienta: podle obsahu dotazu vrátí připravené řádky."""

    def __init__(self) -> None:
        self.queries: list[str] = []
        self._responses: list[tuple[str, list[Row]]] = []

    def respond_with_rows(self, marker: str, rows: list[Row]) -> None:
        """Na dotaz obsahující `marker` odpoví danými řádky."""
        self._responses.insert(0, (marker, rows))

    def respond_with_recording(self, marker: str, file_name: str) -> None:
        """Na dotaz obsahující `marker` odpoví nahranou odpovědí z `fixtures/sparql/`."""
        payload = json.loads((SPARQL_FIXTURES / file_name).read_text(encoding="utf-8"))
        self.respond_with_rows(marker, rows_from_results(payload))

    def select(self, query: str) -> list[Row]:
        self.queries.append(query)
        for marker, rows in self._responses:
            if marker in query:
                return list(rows)
        raise AssertionError(f"Nečekaný SPARQL dotaz: {query}")


@pytest.fixture
def sparql_client() -> FakeSparqlClient:
    """Prázdný falešný SPARQL klient; odpovědi si test připraví sám."""
    return FakeSparqlClient()


@pytest.fixture
def oz_client(sparql_client: FakeSparqlClient) -> FakeSparqlClient:
    """SPARQL klient s nahranými odpověďmi pro občanský zákoník (sb/2012/89)."""
    sparql_client.respond_with_recording(CITATION_QUERY, "oz_citation.json")
    sparql_client.respond_with_recording(VERSIONS_QUERY, "oz_versions.json")
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "oz_2026_fragments_excerpt.json")
    return sparql_client


@pytest.fixture
def oz_catalog(oz_client: FakeSparqlClient) -> EsbirkaCatalog:
    """Katalog e-Sbírky nad nahranými odpověďmi pro občanský zákoník."""
    return EsbirkaCatalog(oz_client)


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
