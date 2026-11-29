"""Testy HTTP klienta SPARQL endpointu e-Sbírky. Síť nahrazuje falešný `urlopen`."""

from __future__ import annotations

import json

from conftest import FakeEndpoint
from esbirka_sparql import HttpSparqlClient

# ---------------------------------------------------------------------------
# HttpSparqlClient
# ---------------------------------------------------------------------------


def test_sparql_posts_query_to_endpoint(endpoint: FakeEndpoint) -> None:
    endpoint.respond_with_rows("SELECT", [])

    HttpSparqlClient().select("SELECT ?x WHERE { ?x ?y ?z }")

    request = endpoint.requests[0]
    assert request.full_url == "https://opendata.eselpoint.gov.cz/sparql"
    assert request.get_method() == "POST"
    assert request.get_header("Accept") == "application/sparql-results+json"
    assert request.get_header("User-agent") == "legal-mcp/0.1"
    assert endpoint.queries == ["SELECT ?x WHERE { ?x ?y ?z }"]


def test_sparql_returns_rows_as_variable_to_value_mappings(endpoint: FakeEndpoint) -> None:
    payload = {
        "results": {
            "bindings": [
                {"a": {"type": "uri", "value": "iri-1"}, "b": {"type": "literal", "value": "x"}},
                {"a": {"type": "uri", "value": "iri-2"}},
            ]
        }
    }
    endpoint.respond("SELECT", json.dumps(payload).encode())

    rows = HttpSparqlClient().select("SELECT ?a ?b WHERE {}")

    assert rows == [{"a": "iri-1", "b": "x"}, {"a": "iri-2"}]
