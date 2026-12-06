"""
Charakterizační testy MCP serveru.

Zachycují chování `mcp_law_server.py` tak, jak je, než se začne měnit
(citace aktu místo názvu souboru, filtr účinnosti, bezpečné filtry). Známé vady
jsou v názvu testu označené `known_defect`. Ollamu nahrazuje `ollama_server`
z conftest.py, databáze je skutečná LanceDB v `tmp_path` postavená přes
sdílené schéma `indexer.make_schema`. Databáze bez manifestu je ta ze schématu 1,
kterou server čte modelem z prostředí.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import runpy
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType
from typing import Any

import lancedb
import pytest
from mcp.server.fastmcp import FastMCP

import indexer
import mcp_law_server
from conftest import FAKE_DIMENSIONS, FakeOllamaServer, FakeSentenceTransformers, fake_vector
from embedding import EmbeddingProfile
from law_model import SCHEMA_VERSION, Manifest
from metadata_store import METADATA_FILE_NAME, SqliteMetadataStore

SERVER_SCRIPT = Path(mcp_law_server.__file__)
OZ_SOURCE = "Sb_2012_89_2026-01-01_IZ.docx"
ZOK_SOURCE = "Sb_2012_90_2024-07-19_IZ.docx"
INITIALIZATION_ERROR = "Chyba inicializace: "
RESULT_SEPARATOR = "\n---\n"
PARAGRAPH_SEPARATOR = "\n\n---\n\n"


# ---------------------------------------------------------------------------
# Pomocné konstrukce
# ---------------------------------------------------------------------------


def row(
    number: str,
    source: str = OZ_SOURCE,
    *,
    heading: str = "",
    breadcrumb: str = "",
    text: str = "",
) -> dict[str, Any]:
    paragraph_text = text or f"Text § {number} ze {source}."
    embed_text = f"{breadcrumb}\n{heading}\n{paragraph_text}"
    return {
        "vector": fake_vector(embed_text),
        "embed_text": embed_text,
        "id": f"{source}_§_{number}",
        "act_id": source,
        "version_id": source,
        "act_citation": "",
        "unit": "paragraf",
        "number": number,
        "label": f"§ {number}",
        "part": 1,
        "part_count": 1,
        "ordinal": 1,
        "heading": heading,
        "group_heading": "",
        "breadcrumb": breadcrumb,
        "text": paragraph_text,
        "footnotes": [],
        "eli": "",
        "valid_from": "2026-01-01",
        "valid_to": None,
        "content_hash": "",
        "source": source,
        "char_count": len(paragraph_text),
    }


BGE_PROFILE = EmbeddingProfile(
    backend="ollama",
    model="bge-m3:latest",
    revision="sha256:bge",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)


def write_manifest(db_path: Path, profile: EmbeddingProfile) -> None:
    """Udělá z databáze tu, kterou indexer postavil daným modelem."""
    manifest = Manifest(schema_version=SCHEMA_VERSION, embedding=profile)
    SqliteMetadataStore(db_path / METADATA_FILE_NAME).reset(manifest)


def create_law_db(db_path: Path, rows: list[dict[str, Any]]) -> None:
    schema = indexer.make_schema(FAKE_DIMENSIONS)
    table = lancedb.connect(str(db_path)).create_table(indexer.TABLE_NAME, schema=schema)
    if rows:
        table.add(rows)


PURCHASE = row(
    "2079",
    heading="Základní ustanovení",
    breadcrumb="ČÁST ČTVRTÁ > HLAVA II > Koupě",
    text="(1) Kupní smlouvou se prodávající zavazuje…",
)
LAW_DB_ROWS = [
    row("1", heading="Předmět úpravy"),
    row("2"),
    PURCHASE,
    row("20790"),
    row("1", ZOK_SOURCE),
]


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "law_db"


@pytest.fixture
def server(
    monkeypatch: pytest.MonkeyPatch, ollama_server: FakeOllamaServer, db_path: Path
) -> ModuleType:
    """Server s čistou lazy inicializací nad databází v `tmp_path`."""
    monkeypatch.setattr(mcp_law_server, "DB_PATH", db_path)
    for cached in ("_db", "_table", "_embedder"):
        monkeypatch.setattr(mcp_law_server, cached, None)
    return mcp_law_server


@pytest.fixture
def law_db(db_path: Path) -> Path:
    create_law_db(db_path, LAW_DB_ROWS)
    return db_path


def result_count(output: str) -> int:
    return output.count("### [")


# ---------------------------------------------------------------------------
# Konfigurace a kontrakt MCP
# ---------------------------------------------------------------------------


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Prostředí bez proměnných serveru; po testu se modul načte znovu s původním prostředím."""
    for variable in ("LAW_DB_PATH", "OLLAMA_HOST", "OLLAMA_MODEL", "LAW_DEVICE"):
        monkeypatch.delenv(variable, raising=False)
    yield monkeypatch
    monkeypatch.undo()
    importlib.reload(mcp_law_server)


def test_configuration_defaults_are_read_at_import(clean_environment: pytest.MonkeyPatch) -> None:
    module = importlib.reload(mcp_law_server)

    configuration = (module.DB_PATH, module.OLLAMA_HOST, module.OLLAMA_MODEL, module.DEVICE)
    assert configuration == (
        Path("./law_db"),
        "http://localhost:11434",
        "nomic-embed-text",
        None,
    )


def test_configuration_is_taken_from_environment_at_import(
    clean_environment: pytest.MonkeyPatch,
) -> None:
    clean_environment.setenv("LAW_DB_PATH", "/data/law_db")
    clean_environment.setenv("OLLAMA_HOST", "http://ollama:11434")
    clean_environment.setenv("OLLAMA_MODEL", "bge-m3")
    clean_environment.setenv("LAW_DEVICE", "cuda")

    module = importlib.reload(mcp_law_server)

    configuration = (module.DB_PATH, module.OLLAMA_HOST, module.OLLAMA_MODEL, module.DEVICE)
    assert configuration == (
        Path("/data/law_db"),
        "http://ollama:11434",
        "bge-m3",
        "cuda",
    )


def test_server_exposes_three_tools_with_their_parameters() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    assert {tool.name: tool.inputSchema["properties"] for tool in tools} == {
        "search_law": {
            "query": {"title": "Query", "type": "string"},
            "top_k": {"default": 5, "title": "Top K", "type": "integer"},
            "source_filter": {"default": "", "title": "Source Filter", "type": "string"},
        },
        "get_paragraph": {
            "number": {"title": "Number", "type": "string"},
            "source_filter": {"default": "", "title": "Source Filter", "type": "string"},
        },
        "list_sources": {},
    }


def test_server_requires_only_query_and_number() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    assert {tool.name: tool.inputSchema.get("required", []) for tool in tools} == {
        "search_law": ["query"],
        "get_paragraph": ["number"],
        "list_sources": [],
    }


# ---------------------------------------------------------------------------
# Lazy inicializace
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call_tool",
    [
        lambda server: server.search_law("koupě"),
        lambda server: server.get_paragraph("1"),
        lambda server: server.list_sources(),
    ],
    ids=["search_law", "get_paragraph", "list_sources"],
)
def test_every_tool_reports_missing_database(server: ModuleType, call_tool: Any) -> None:
    output = call_tool(server)

    assert output.startswith(f"{INITIALIZATION_ERROR}LanceDB databáze neexistuje: ")
    assert "Spusť nejdříve indexer.py" in output


def test_tool_reports_missing_table(server: ModuleType, db_path: Path) -> None:
    lancedb.connect(str(db_path)).create_table("other", data=[{"id": "x"}])

    output = server.list_sources()

    assert output.startswith(f"{INITIALIZATION_ERROR}Tabulka 'law_chunks' neexistuje v ")


def test_failed_initialization_is_retried_on_next_call(server: ModuleType, db_path: Path) -> None:
    server.list_sources()
    create_law_db(db_path, LAW_DB_ROWS)

    output = server.list_sources()

    assert output.startswith("# Zaindexované zákony")


def test_successful_initialization_is_reused(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server.list_sources()
    monkeypatch.setattr(server, "DB_PATH", tmp_path / "missing")

    output = server.list_sources()

    assert output.startswith("# Zaindexované zákony")


def test_search_of_a_database_without_manifest_uses_the_configured_model(
    server: ModuleType,
    law_db: Path,
    ollama_server: FakeOllamaServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "OLLAMA_MODEL", "bge-m3")
    monkeypatch.setattr(server, "OLLAMA_HOST", "http://ollama:11434")

    server.search_law("koupě")

    assert ollama_server.hosts == ["http://ollama:11434"]
    assert ollama_server.embedded == [("bge-m3:latest", ["koupě"])]


def test_search_embeds_the_query_with_the_model_and_prefix_of_the_manifest(
    server: ModuleType, law_db: Path, ollama_server: FakeOllamaServer
) -> None:
    write_manifest(law_db, replace(BGE_PROFILE, query_prefix="query: "))

    server.search_law("koupě")

    assert ollama_server.embedded == [("bge-m3:latest", ["query: koupě"])]


def test_search_loads_an_in_process_model_on_the_configured_device(
    server: ModuleType,
    law_db: Path,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "DEVICE", "cpu")
    write_manifest(
        law_db,
        EmbeddingProfile(
            backend="sentence-transformers",
            model="BAAI/bge-m3",
            revision="5617a9f61b028005a4858fdac845db406aefb181",
            dimensions=FAKE_DIMENSIONS,
            context_tokens=8192,
        ),
    )

    server.search_law("koupě")

    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cpu")]


def test_search_refuses_a_model_that_changed_since_the_database_was_built(
    server: ModuleType, law_db: Path
) -> None:
    write_manifest(law_db, replace(BGE_PROFILE, revision="sha256:starsi"))

    output = server.search_law("koupě")

    assert output.startswith(f"{INITIALIZATION_ERROR}Model bge-m3:latest se od vzniku databáze")


def test_search_reports_a_database_built_in_an_older_schema(
    server: ModuleType, law_db: Path
) -> None:
    manifest = Manifest(schema_version=SCHEMA_VERSION - 1, embedding=BGE_PROFILE)
    SqliteMetadataStore(law_db / METADATA_FILE_NAME).reset(manifest)

    output = server.search_law("koupě")

    assert output.startswith(
        f"{INITIALIZATION_ERROR}Databáze vznikla ve schématu {SCHEMA_VERSION - 1}"
    )
    assert "--recreate" in output


def test_tools_that_do_not_search_work_without_the_model(
    server: ModuleType, law_db: Path, ollama_server: FakeOllamaServer
) -> None:
    write_manifest(law_db, BGE_PROFILE)
    ollama_server.connection_error = ConnectionError("Connection refused")

    assert server.list_sources().startswith("# Zaindexované zákony")
    assert server.get_paragraph("2079").startswith("### [1] § 2079")


# ---------------------------------------------------------------------------
# search_law
# ---------------------------------------------------------------------------


def test_search_ranks_paragraph_with_identical_embed_text_first(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law(PURCHASE["embed_text"])

    first_result = output.split(RESULT_SEPARATOR)[0]
    assert "### [1] § 2079 – Základní ustanovení" in first_result
    assert "relevance: 100.00%" in first_result


def test_search_formats_result_with_heading_breadcrumb_text_and_source(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law(PURCHASE["embed_text"], top_k=1)

    assert output == (
        f"# Výsledky vyhledávání: '{PURCHASE['embed_text']}'\n"
        "\n"
        "### [1] § 2079 – Základní ustanovení\n"
        "*ČÁST ČTVRTÁ > HLAVA II > Koupě*\n"
        "\n"
        "(1) Kupní smlouvou se prodávající zavazuje…\n"
        "\n"
        f"*zdroj: {OZ_SOURCE} | relevance: 100.00%*\n"
        f"{RESULT_SEPARATOR}"
    )


def test_search_omits_heading_dash_and_breadcrumb_line_when_empty(
    server: ModuleType, law_db: Path
) -> None:
    paragraph_2 = row("2")

    output = server.search_law(paragraph_2["embed_text"], top_k=1)

    assert "### [1] § 2\n\nText § 2 ze" in output


def test_search_returns_five_results_by_default(server: ModuleType, law_db: Path) -> None:
    assert result_count(server.search_law("koupě")) == 5


@pytest.mark.parametrize(("top_k", "expected"), [(0, 1), (-3, 1), (50, 20)])
def test_search_clamps_top_k_between_1_and_20(
    server: ModuleType, db_path: Path, top_k: int, expected: int
) -> None:
    create_law_db(db_path, [row(str(number)) for number in range(1, 26)])

    assert result_count(server.search_law("koupě", top_k=top_k)) == expected


def test_search_source_filter_matches_substring_of_source(server: ModuleType, law_db: Path) -> None:
    output = server.search_law("koupě", top_k=20, source_filter="2012_90")

    assert result_count(output) == 1
    assert f"zdroj: {ZOK_SOURCE}" in output


def test_known_defect_search_source_filter_by_law_abbreviation_finds_nothing(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law("koupě", source_filter="oz")

    assert output == "Žádné výsledky pro dotaz: 'koupě'"


def test_known_defect_search_source_filter_with_apostrophe_breaks_the_query(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law("koupě", source_filter="o'z")

    assert output.startswith("Chyba vyhledávání: ")


def test_search_reports_embedding_failure(
    server: ModuleType, law_db: Path, ollama_server: FakeOllamaServer
) -> None:
    ollama_server.connection_error = ConnectionError("Connection refused")

    output = server.search_law("koupě")

    assert output.startswith("Chyba vyhledávání: Ollama neodpovídá: Connection refused")


# ---------------------------------------------------------------------------
# get_paragraph
# ---------------------------------------------------------------------------


def test_get_paragraph_matches_number_exactly(server: ModuleType, law_db: Path) -> None:
    output = server.get_paragraph("2079")

    assert result_count(output) == 1
    assert "### [1] § 2079 – Základní ustanovení" in output


def test_get_paragraph_returns_paragraph_from_every_source(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_paragraph("1")

    assert output.count(PARAGRAPH_SEPARATOR) == 1
    assert f"zdroj: {OZ_SOURCE}" in output
    assert f"zdroj: {ZOK_SOURCE}" in output


def test_get_paragraph_shows_no_relevance(server: ModuleType, law_db: Path) -> None:
    assert "relevance" not in server.get_paragraph("2079")


def test_get_paragraph_returns_at_most_five_results(server: ModuleType, db_path: Path) -> None:
    create_law_db(db_path, [row("1", f"zakon_{number}.docx") for number in range(7)])

    assert result_count(server.get_paragraph("1")) == 5


def test_get_paragraph_narrows_result_by_source_filter(server: ModuleType, law_db: Path) -> None:
    output = server.get_paragraph("1", source_filter="2012_90")

    assert result_count(output) == 1
    assert f"zdroj: {ZOK_SOURCE}" in output


def test_get_paragraph_reports_missing_paragraph(server: ModuleType, law_db: Path) -> None:
    assert server.get_paragraph("9999") == "§ 9999 nebyl nalezen"


def test_get_paragraph_reports_missing_paragraph_in_filtered_source(
    server: ModuleType, law_db: Path
) -> None:
    assert server.get_paragraph("2079", source_filter="2012_90") == (
        "§ 2079 nebyl nalezen v '2012_90'"
    )


def test_known_defect_get_paragraph_number_with_apostrophe_breaks_the_query(
    server: ModuleType, law_db: Path
) -> None:
    assert server.get_paragraph("1'").startswith("Chyba dotazu: ")


# ---------------------------------------------------------------------------
# list_sources
# ---------------------------------------------------------------------------


def test_list_sources_counts_paragraphs_per_source_sorted_by_name(
    server: ModuleType, db_path: Path
) -> None:
    create_law_db(db_path, list(reversed(LAW_DB_ROWS)))

    assert server.list_sources() == (
        "# Zaindexované zákony (5 paragrafů celkem)\n"
        "\n"
        f"- **{OZ_SOURCE}**: 4 paragrafů\n"
        f"- **{ZOK_SOURCE}**: 1 paragrafů"
    )


def test_list_sources_counts_more_rows_than_default_search_limit(
    server: ModuleType, db_path: Path
) -> None:
    create_law_db(db_path, [row(str(number)) for number in range(1, 26)])

    assert f"- **{OZ_SOURCE}**: 25 paragrafů" in server.list_sources()


def test_list_sources_of_empty_table_reports_zero_paragraphs(
    server: ModuleType, db_path: Path
) -> None:
    create_law_db(db_path, [])

    assert server.list_sources() == "# Zaindexované zákony (0 paragrafů celkem)\n"


# ---------------------------------------------------------------------------
# Spuštění z příkazové řádky
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ServerRun:
    transport: str
    port: int


@pytest.fixture
def server_runs(monkeypatch: pytest.MonkeyPatch) -> list[ServerRun]:
    """Zaznamená spuštění serveru místo skutečného `FastMCP.run`.

    Argumenty se ověřují proti podpisu skutečné metody, takže volání, které by
    skutečný server odmítl, selže i tady.
    """
    runs: list[ServerRun] = []
    real_signature = inspect.signature(FastMCP.run)

    def run(server: FastMCP, *args: Any, **kwargs: Any) -> None:
        arguments = real_signature.bind(server, *args, **kwargs)
        arguments.apply_defaults()
        runs.append(ServerRun(arguments.arguments["transport"], server.settings.port))

    monkeypatch.setattr(FastMCP, "run", run)
    return runs


def run_script(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr("sys.argv", [SERVER_SCRIPT.name, *arguments])
    runpy.run_path(str(SERVER_SCRIPT), run_name="__main__")


def test_script_serves_over_stdio_by_default(
    monkeypatch: pytest.MonkeyPatch, server_runs: list[ServerRun]
) -> None:
    run_script(monkeypatch)

    assert [run.transport for run in server_runs] == ["stdio"]


def test_main_serves_over_sse_on_given_port(
    monkeypatch: pytest.MonkeyPatch, server_runs: list[ServerRun]
) -> None:
    monkeypatch.setattr(mcp_law_server.mcp.settings, "port", mcp_law_server.mcp.settings.port)

    mcp_law_server.main(["--transport", "sse", "--port", "8765"])

    assert server_runs == [ServerRun("sse", 8765)]


def test_main_serves_over_sse_on_port_8765_by_default(
    monkeypatch: pytest.MonkeyPatch, server_runs: list[ServerRun]
) -> None:
    monkeypatch.setattr(mcp_law_server.mcp.settings, "port", mcp_law_server.mcp.settings.port)

    mcp_law_server.main(["--transport", "sse"])

    assert server_runs == [ServerRun("sse", 8765)]
