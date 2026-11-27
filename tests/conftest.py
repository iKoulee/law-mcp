"""Sdílené fixtures: zákaz sítě a náhrada SPARQL endpointu nahranými odpověďmi."""

from __future__ import annotations

import io
import json
import socket
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest

SPARQL_FIXTURES = Path(__file__).parent / "fixtures" / "sparql"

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
            urllib.parse.parse_qs(request.data.decode())["query"][0]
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
