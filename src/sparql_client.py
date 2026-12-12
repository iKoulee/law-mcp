"""
Klient SPARQL endpointu: rozhraní pro dotazy a jeho implementace nad HTTP.

Adresu endpointu dává ten, kdo klienta skládá; modul žádný zdroj nezná.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Protocol

USER_AGENT = "legal-mcp/0.1"
TIMEOUT_S = 180

type Row = dict[str, str]


class SparqlClient(Protocol):
    """Spouští SELECT dotazy a vrací řádky jako slovníky proměnná → hodnota."""

    def select(self, query: str) -> list[Row]: ...


def rows_from_results(payload: dict[str, Any]) -> list[Row]:
    """Převede tělo odpovědi `application/sparql-results+json` na řádky."""
    return [
        {name: cell["value"] for name, cell in row.items()}
        for row in payload["results"]["bindings"]
    ]


class HttpSparqlClient:
    """SPARQL klient nad HTTP POST."""

    def __init__(
        self,
        endpoint: str,
        user_agent: str = USER_AGENT,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        self._endpoint = endpoint
        self._user_agent = user_agent
        self._timeout_s = timeout_s

    def select(self, query: str) -> list[Row]:
        body = urllib.parse.urlencode({"query": query}).encode()
        request = urllib.request.Request(
            self._endpoint,
            data=body,
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": self._user_agent,
            },
        )
        with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
            payload = json.load(response)
        return rows_from_results(payload)
