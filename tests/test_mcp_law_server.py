"""
Testy MCP serveru: konfigurace, líná inicializace, nástroje a překlad chyb na hranici.

Databáze je skutečná LanceDB a skutečné `metadata.sqlite` v `tmp_path`, postavené
jako od indexeru (manifest, akty, znění, členění, aliasy). Ollamu nahrazuje
`ollama_server` z conftest.py, dnešní den je pevný (`server.today`).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import runpy
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import lancedb
import pytest
from mcp.server.fastmcp import FastMCP

import indexer
import mcp_law_server
from act_catalog import ActCatalog
from chunk_table import ChunkTable
from conftest import (
    FAKE_DIMENSIONS,
    OZ_ACT,
    OZ_ACT_VERSION,
    FakeOllamaServer,
    FakeScheduler,
    FakeSentenceTransformers,
    chunk_row,
)
from embedding import EmbeddingProfile
from embedding_backends import BackendSettings
from fulltext_analysis import ANALYZER
from idle_embedder import IdleRelease
from law_library import LawLibrary, Overview
from law_model import (
    SCHEMA_VERSION,
    Amendment,
    Division,
    Manifest,
    OutlineEntry,
    Reference,
    ReferenceKind,
    Repeal,
    UnitChange,
    UnitChangeKind,
    UnitKind,
)
from metadata_store import METADATA_FILE_NAME, OutdatedMetadataError, SqliteMetadataStore

SERVER_SCRIPT = Path(mcp_law_server.__file__)
INITIALIZATION_ERROR = "Chyba inicializace: "
TODAY = date(2026, 6, 1)
OZ_2026 = OZ_ACT_VERSION  # účinné 2026-01-01 až 2026-12-31
OZ_2027 = replace(
    OZ_ACT_VERSION, version_id="cz/sb/2012/89/2027-01-01", valid_from="2027-01-01", valid_to=None
)
ZOK_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2012/90",
    source_key="sb/2012/90",
    number="90",
    citation="90/2012 Sb.",
    title="Zákon o obchodních společnostech a družstvech (zákon o obchodních korporacích)",
)
ZOK_2026 = replace(
    OZ_ACT_VERSION, version_id="cz/sb/2012/90/2026-01-01", act_id=ZOK_ACT.act_id, valid_to=None
)
# Novela, kterou zná jen katalog: znění OZ od 1. 1. 2027 vzniklo z ní.
AMENDING_ACT = replace(
    OZ_ACT,
    act_id="cz/sb/2026/270",
    source_key="sb/2026/270",
    year=2026,
    number="270",
    citation="270/2026 Sb.",
    title="Zákon, kterým se mění zákon č. 89/2012 Sb., občanský zákoník",
)
ACT_CATALOG = ActCatalog(
    source_system="esbirka",
    acts=[OZ_ACT, ZOK_ACT, AMENDING_ACT],
    amendments=[Amendment(AMENDING_ACT.act_id, OZ_ACT.act_id, effective_from="2027-01-01")],
)
PURCHASE_TEXT = "(1) Kupní smlouvou se prodávající zavazuje…"
OZ_OUTLINE = [
    OutlineEntry(
        Division("/dokument/norma/cast_4", "ČÁST ČTVRTÁ", "RELATIVNÍ MAJETKOVÁ PRÁVA"),
        1,
        "§ 1721",
        "§ 3014",
        1290,
    )
]

BGE_PROFILE = EmbeddingProfile(
    backend="ollama",
    model="bge-m3:latest",
    revision="sha256:bge",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)


def oz_row(chunk_id: str, number: str, text: str, **fields: Any) -> dict[str, Any]:
    """Řádek občanského zákoníku, ve výchozím stavu ze znění účinného v roce 2026."""
    validity = {"valid_from": OZ_2026.valid_from, "valid_to": OZ_2026.valid_to}
    return chunk_row(chunk_id, text=text, number=number, label=f"§ {number}", **(validity | fields))


IN_PROCESS_PROFILE = EmbeddingProfile(
    backend="sentence-transformers",
    model="BAAI/bge-m3",
    revision="5617a9f61b028005a4858fdac845db406aefb181",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=8192,
)

LAW_DB_ROWS = [
    oz_row("oz26/par_1", "1", "Soukromé právo chrání důstojnost.", heading="Předmět úpravy"),
    oz_row("oz26/par_2", "2", "Každé ustanovení se vykládá podle smyslu."),
    oz_row(
        "oz26/par_2079",
        "2079",
        PURCHASE_TEXT,
        heading="Základní ustanovení",
        breadcrumb="ČÁST ČTVRTÁ > HLAVA II > Koupě",
    ),
    oz_row("oz26/par_3", "3", "Soukromé právo spočívá na zásadách."),
    oz_row(
        "oz27/par_2079",
        "2079",
        "(1) Kupní smlouvou se prodávající zavazuje, nově…",
        version_id=OZ_2027.version_id,
        valid_from=OZ_2027.valid_from,
        valid_to=OZ_2027.valid_to,
    ),
    chunk_row(
        "zok26/par_1",
        ZOK_2026.version_id,
        "Tento zákon upravuje obchodní korporace.",
        act_id=ZOK_ACT.act_id,
        act_citation=ZOK_ACT.citation,
    ),
]


def build_metadata(db_path: Path, profile: EmbeddingProfile = BGE_PROFILE) -> SqliteMetadataStore:
    """Metadata databáze, jak je zapíše indexer daným modelem."""
    store = SqliteMetadataStore(db_path / METADATA_FILE_NAME)
    store.reset(Manifest(schema_version=SCHEMA_VERSION, embedding=profile, analyzer=ANALYZER))
    store.register(OZ_ACT, OZ_2026, OZ_OUTLINE)
    store.register(OZ_ACT, OZ_2027)
    store.register(ZOK_ACT, ZOK_2026)
    store.replace_aliases({OZ_ACT.act_id: ["OZ"], ZOK_ACT.act_id: ["ZOK"]})
    store.replace_act_catalog(ACT_CATALOG)
    return store


def create_table(db_path: Path, rows: list[dict[str, Any]]) -> None:
    schema = indexer.make_schema(FAKE_DIMENSIONS)
    table = lancedb.connect(str(db_path)).create_table(indexer.TABLE_NAME, schema=schema)
    if rows:
        table.add(rows)


def build_fulltext_index(db_path: Path) -> None:
    table = lancedb.connect(str(db_path)).open_table(indexer.TABLE_NAME)
    ChunkTable(table).build_fulltext_index()


def create_law_db(db_path: Path, rows: list[dict[str, Any]] = LAW_DB_ROWS) -> None:
    build_metadata(db_path)
    create_table(db_path, rows)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "law_db"


@pytest.fixture
def server(
    monkeypatch: pytest.MonkeyPatch, ollama_server: FakeOllamaServer, db_path: Path
) -> ModuleType:
    """Server s čistou línou inicializací nad databází v `tmp_path` a pevným dnešním dnem."""
    monkeypatch.setattr(mcp_law_server, "DB_PATH", db_path)
    monkeypatch.setattr(mcp_law_server, "_library", None)
    monkeypatch.setattr(mcp_law_server, "today", lambda: TODAY)
    return mcp_law_server


@pytest.fixture
def law_db(db_path: Path) -> Path:
    create_law_db(db_path)
    return db_path


def result_count(output: str) -> int:
    return output.count("### [")


# ---------------------------------------------------------------------------
# Konfigurace a kontrakt MCP
# ---------------------------------------------------------------------------


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Prostředí bez proměnných serveru; po testu se modul načte znovu s původním prostředím."""
    for variable in (
        "LAW_DB_PATH",
        "OLLAMA_HOST",
        "LAW_DEVICE",
        "LAW_SEARCH",
        "LAW_MODEL_IDLE_MINUTES",
    ):
        monkeypatch.delenv(variable, raising=False)
    yield monkeypatch
    monkeypatch.undo()
    importlib.reload(mcp_law_server)


def configuration(module: ModuleType) -> tuple[object, ...]:
    return (module.DB_PATH, module.OLLAMA_HOST, module.DEVICE, module.SEARCH_METHOD)


def test_configuration_defaults_are_read_at_import(clean_environment: pytest.MonkeyPatch) -> None:
    module = importlib.reload(mcp_law_server)

    assert configuration(module) == (Path("./law_db"), "http://localhost:11434", None, "vector")


def test_model_is_released_after_fifteen_idle_minutes_by_default(
    clean_environment: pytest.MonkeyPatch,
) -> None:
    module = importlib.reload(mcp_law_server)

    assert module.MODEL_IDLE_MINUTES == 15


def test_model_idle_minutes_are_taken_from_environment_at_import(
    clean_environment: pytest.MonkeyPatch,
) -> None:
    clean_environment.setenv("LAW_MODEL_IDLE_MINUTES", "0")

    module = importlib.reload(mcp_law_server)

    assert module.MODEL_IDLE_MINUTES == 0


def test_configuration_is_taken_from_environment_at_import(
    clean_environment: pytest.MonkeyPatch,
) -> None:
    clean_environment.setenv("LAW_DB_PATH", "/data/law_db")
    clean_environment.setenv("OLLAMA_HOST", "http://ollama:11434")
    clean_environment.setenv("LAW_DEVICE", "cuda")
    clean_environment.setenv("LAW_SEARCH", "fulltext")

    module = importlib.reload(mcp_law_server)

    assert configuration(module) == (
        Path("/data/law_db"),
        "http://ollama:11434",
        "cuda",
        "fulltext",
    )


def test_server_exposes_its_tools_with_their_required_parameters() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    assert {tool.name: tool.inputSchema.get("required", []) for tool in tools} == {
        "search_law": ["query"],
        "get_provision": ["act", "unit"],
        "find_act": ["query"],
        "act_structure": ["act"],
        "changes_since": ["since"],
        "provision_history": ["act", "unit"],
        "provision_references": ["act"],
        "database_info": [],
    }


def test_instructions_name_both_sources_with_an_example_of_each() -> None:
    instructions = mcp_law_server.mcp.instructions or ""

    assert all(words in instructions for words in ("e-Sbírka", "EUR-Lex", "89/2012 Sb.", "GDPR"))


def test_instructions_name_the_history_of_a_provision() -> None:
    assert "provision_history" in (mcp_law_server.mcp.instructions or "")


def test_instructions_name_the_references_of_a_provision() -> None:
    assert "provision_references" in (mcp_law_server.mcp.instructions or "")


def test_provision_tool_names_the_whole_text_of_a_version_without_units() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    provision = next(tool for tool in tools if tool.name == "get_provision")
    assert "celý text" in (provision.description or "")


def test_provision_tool_names_the_units_of_eu_acts() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    provision = next(tool for tool in tools if tool.name == "get_provision")
    assert "bod 12 odůvodnění" in (provision.description or "")


def test_provision_tool_names_the_points_of_chapters() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    provision = next(tool for tool in tools if tool.name == "get_provision")
    assert "bod 1.1.3" in (provision.description or "")


def tool_description(name: str) -> str:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())
    return next(tool.description or "" for tool in tools if tool.name == name)


def test_search_law_asks_for_a_question_instead_of_keywords() -> None:
    # Heslo „limit obratu pro registraci k DPH“ našlo pokyny k formulářům, ne § 6 zákona o DPH.
    assert "Kdy se osoba povinná k dani stane plátcem DPH?" in tool_description("search_law")


def test_search_law_asks_to_narrow_the_search_to_a_known_act() -> None:
    assert "Víš-li, ve kterém předpisu hledat, zadej act" in tool_description("search_law")


def test_search_law_asks_to_search_again_when_the_hits_miss_the_question() -> None:
    assert "Neodpovídají-li výsledky otázce" in tool_description("search_law")


def test_get_provision_says_the_start_of_a_version_is_not_a_change_of_the_unit() -> None:
    # Model vydával začátek znění zákona o DPH od 1. 10. 2021 za den změny limitu v § 6.
    assert "neznamená, že se ustanovení ten den změnilo" in tool_description("get_provision")


def test_instructions_send_questions_about_changes_of_a_provision_to_its_history() -> None:
    instructions = mcp_law_server.mcp.instructions or ""

    assert "kdy a jak se ustanovení měnilo, zjisti z provision_history" in instructions


def test_instructions_say_an_eu_act_may_apply_later_than_it_enters_into_force() -> None:
    instructions = mcp_law_server.mcp.instructions or ""

    assert "vstup v platnost není den, od kterého se použije" in instructions


def test_every_day_parameter_asks_not_to_guess_today() -> None:
    # Gemma zadala jako dnešek 2024-05-20, den, který zná z tréninku.
    tools = asyncio.run(mcp_law_server.mcp.list_tools())
    with_today = [tool for tool in tools if {"date", "until"} & set(tool.inputSchema["properties"])]

    assert with_today
    assert all("dnešní den neodhaduj" in (tool.description or "") for tool in with_today)


def test_instructions_ask_to_leave_the_day_empty_for_today() -> None:
    assert "pro dnešek nech datum prázdné" in (mcp_law_server.mcp.instructions or "")


def test_instructions_ask_for_a_question_in_search_law() -> None:
    assert "search_law hledá podle smyslu otázky" in (mcp_law_server.mcp.instructions or "")


def test_search_law_takes_act_and_date_as_optional_parameters() -> None:
    tools = asyncio.run(mcp_law_server.mcp.list_tools())

    search = next(tool for tool in tools if tool.name == "search_law")
    assert set(search.inputSchema["properties"]) == {"query", "top_k", "act", "date"}


# ---------------------------------------------------------------------------
# Líná inicializace
# ---------------------------------------------------------------------------

EVERY_TOOL: dict[str, Callable[[ModuleType], str]] = {
    "search_law": lambda server: server.search_law("koupě"),
    "get_provision": lambda server: server.get_provision("OZ", "§ 1"),
    "find_act": lambda server: server.find_act("OZ"),
    "act_structure": lambda server: server.act_structure("OZ"),
    "changes_since": lambda server: server.changes_since("2026-01-01"),
    "database_info": lambda server: server.database_info(),
}


@pytest.mark.parametrize("call_tool", EVERY_TOOL.values(), ids=EVERY_TOOL.keys())
def test_every_tool_reports_missing_database(
    server: ModuleType, call_tool: Callable[[ModuleType], str]
) -> None:
    output = call_tool(server)

    assert output.startswith(f"{INITIALIZATION_ERROR}Databáze ")
    assert "neexistuje" in output
    assert "indexer.py" in output


def test_database_without_manifest_is_refused_with_advice_to_rebuild(
    server: ModuleType, db_path: Path
) -> None:
    create_table(db_path, LAW_DB_ROWS)

    output = server.database_info()

    assert output.startswith(f"{INITIALIZATION_ERROR}Databáze {db_path} nemá manifest")
    assert "--recreate" in output


def test_database_built_in_an_older_schema_is_refused_with_advice_to_rebuild(
    server: ModuleType, law_db: Path
) -> None:
    manifest = Manifest(schema_version=SCHEMA_VERSION - 1, embedding=BGE_PROFILE, analyzer=ANALYZER)
    SqliteMetadataStore(law_db / METADATA_FILE_NAME).reset(manifest)

    output = server.database_info()

    assert output.startswith(
        f"{INITIALIZATION_ERROR}Databáze vznikla ve schématu {SCHEMA_VERSION - 1}"
    )
    assert "--recreate" in output


def test_tool_answers_metadata_of_an_older_revision_with_advice_to_update(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def needs_newer_metadata(library: LawLibrary) -> Overview:
        raise OutdatedMetadataError(revision=0, required_revision=1)

    monkeypatch.setattr(LawLibrary, "overview", needs_newer_metadata)

    output = server.database_info()

    assert output == str(OutdatedMetadataError(revision=0, required_revision=1))


def test_tool_reports_missing_table(server: ModuleType, db_path: Path) -> None:
    build_metadata(db_path)

    output = server.database_info()

    assert output.startswith(f"{INITIALIZATION_ERROR}Tabulka law_chunks v {db_path} neexistuje.")


def test_unknown_search_method_is_reported(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "SEARCH_METHOD", "hadani")

    output = server.database_info()

    assert output == (
        f"{INITIALIZATION_ERROR}Neznámý způsob hledání 'hadani', "
        "známé jsou: vector, fulltext, hybrid."
    )


def test_full_text_search_over_an_index_of_another_analysis_is_refused_with_advice_to_rebuild(
    server: ModuleType, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = build_metadata(db_path)
    store.reset(Manifest(SCHEMA_VERSION, embedding=BGE_PROFILE, analyzer="cs-light-0"))
    create_table(db_path, [])
    monkeypatch.setattr(server, "SEARCH_METHOD", "fulltext")

    output = server.database_info()

    assert output.startswith(f"{INITIALIZATION_ERROR}Fulltextový index vznikl analýzou textu")
    assert "--recreate" in output


def test_search_law_finds_inflected_words_with_the_full_text_search(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_fulltext_index(law_db)
    monkeypatch.setattr(server, "SEARCH_METHOD", "fulltext")

    output = server.search_law("kupni smlouvy", act="OZ")

    assert "§ 2079" in output


def test_search_law_after_the_data_date_names_it(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_fulltext_index(law_db)
    monkeypatch.setattr(server, "SEARCH_METHOD", "fulltext")

    output = server.search_law("kupni smlouvy", act="OZ", date="2026-12-01")

    assert output.startswith(
        "Stav ke dni 1. 12. 2026; dnes je 1. 6. 2026. Data e-Sbírky jsou ke dni 27. 11. 2026;"
    )


def test_failed_initialization_is_retried_on_next_call(server: ModuleType, db_path: Path) -> None:
    server.database_info()
    create_law_db(db_path)

    output = server.database_info()

    assert output.startswith("# Databáze zákonů")


def test_successful_initialization_is_reused(
    server: ModuleType, law_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server.database_info()
    monkeypatch.setattr(server, "DB_PATH", tmp_path / "missing")

    output = server.database_info()

    assert output.startswith("# Databáze zákonů")


def test_tools_that_do_not_search_work_without_the_model(
    server: ModuleType, law_db: Path, ollama_server: FakeOllamaServer
) -> None:
    ollama_server.connection_error = ConnectionError("Connection refused")

    assert server.database_info().startswith("# Databáze zákonů")
    assert "# 89/2012 Sb., § 2079" in server.get_provision("OZ", "§ 2079")


# ---------------------------------------------------------------------------
# search_law
# ---------------------------------------------------------------------------


def test_search_embeds_the_query_with_the_model_and_prefix_of_the_manifest(
    server: ModuleType, db_path: Path, ollama_server: FakeOllamaServer
) -> None:
    build_metadata(db_path, replace(BGE_PROFILE, query_prefix="query: "))
    create_table(db_path, LAW_DB_ROWS)

    server.search_law("koupě")

    assert ollama_server.embedded == [("bge-m3:latest", ["query: koupě"])]


def test_search_loads_an_in_process_model_on_the_configured_device(
    server: ModuleType,
    db_path: Path,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "DEVICE", "cpu")
    build_metadata(db_path, IN_PROCESS_PROFILE)
    create_table(db_path, LAW_DB_ROWS)

    server.search_law("koupě")

    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cpu")]


def test_search_loads_the_model_again_after_it_was_released_for_idleness(
    db_path: Path, sentence_transformers: FakeSentenceTransformers
) -> None:
    build_metadata(db_path, IN_PROCESS_PROFILE)
    create_table(db_path, LAW_DB_ROWS)
    scheduler = FakeScheduler()
    release = IdleRelease(
        after=timedelta(minutes=15), scheduler=scheduler, release_memory=lambda: None
    )
    library = mcp_law_server.open_library(db_path, BackendSettings(), "vector", release)
    library.search("koupě", TODAY, 5)

    scheduler.fire_last()
    library.search("koupě", TODAY, 5)

    assert len(sentence_transformers.loaded) == 2


def test_search_refuses_a_model_that_changed_since_the_database_was_built(
    server: ModuleType, db_path: Path
) -> None:
    build_metadata(db_path, replace(BGE_PROFILE, revision="sha256:starsi"))
    create_table(db_path, LAW_DB_ROWS)

    output = server.search_law("koupě")

    assert output.startswith("Chyba vyhledávání: Model bge-m3:latest se od vzniku databáze")


def test_search_reports_embedding_failure(
    server: ModuleType, law_db: Path, ollama_server: FakeOllamaServer
) -> None:
    ollama_server.connection_error = ConnectionError("Connection refused")

    output = server.search_law("koupě")

    assert output.startswith("Chyba vyhledávání: Ollama neodpovídá: Connection refused")


def test_search_ranks_the_unit_with_identical_text_first_and_names_its_act(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law(PURCHASE_TEXT)

    first_result = output.split(mcp_law_server.RESULT_SEPARATOR)[0]
    assert "### [1] 89/2012 Sb., § 2079 – Základní ustanovení" in first_result
    assert "relevance: 100.00%" in first_result


def test_search_finds_only_versions_effective_today(server: ModuleType, law_db: Path) -> None:
    output = server.search_law("koupě", top_k=20)

    assert result_count(output) == 5
    assert "nově" not in output


def test_search_on_a_given_date_finds_the_version_effective_then(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law("koupě", top_k=20, date="2027-06-01")

    assert result_count(output) == 2
    assert "nově" in output


def test_search_in_an_act_named_by_its_alias_finds_only_that_act(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law("koupě", top_k=20, act="ZOK")

    assert result_count(output) == 1
    assert "### [1] 90/2012 Sb., § 1" in output


def test_search_returns_five_results_by_default(server: ModuleType, law_db: Path) -> None:
    assert result_count(server.search_law("koupě")) == 5


@pytest.mark.parametrize(("top_k", "expected"), [(0, 1), (-3, 1), (50, 20)])
def test_search_clamps_top_k_between_1_and_20(
    server: ModuleType, db_path: Path, top_k: int, expected: int
) -> None:
    rows = [oz_row(f"oz26/par_{number}", str(number), f"text {number}") for number in range(25)]
    create_law_db(db_path, rows)

    assert result_count(server.search_law("koupě", top_k=top_k)) == expected


def test_search_in_an_act_with_an_apostrophe_reports_unknown_act(
    server: ModuleType, law_db: Path
) -> None:
    output = server.search_law("koupě", act="o'z")

    assert output == "Akt „o'z“ v databázi není. Najdi ho nástrojem find_act."


def test_search_on_an_invalid_date_explains_the_format(server: ModuleType, law_db: Path) -> None:
    output = server.search_law("koupě", date="1. 6. 2026")

    assert output == "Neplatné datum „1. 6. 2026“: zadej ho jako RRRR-MM-DD, např. 2026-06-01."


# ---------------------------------------------------------------------------
# get_provision
# ---------------------------------------------------------------------------


def test_get_provision_after_the_data_date_names_it(server: ModuleType, law_db: Path) -> None:
    output = server.get_provision("89/2012 Sb.", "§ 2079", date="2026-12-01")

    assert output.startswith(
        "Stav ke dni 1. 12. 2026; dnes je 1. 6. 2026. Data e-Sbírky jsou ke dni 27. 11. 2026; "
        "novely vyhlášené později v nich nejsou."
    )


def test_get_provision_returns_the_unit_in_the_version_effective_today(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_provision("89/2012 Sb.", "§ 2079")

    assert output.startswith(
        "Stav ke dni 1. 6. 2026 (dnes).\n\n"
        "# 89/2012 Sb., § 2079 – Základní ustanovení\nZákon občanský zákoník"
    )
    assert PURCHASE_TEXT in output
    assert output.endswith("*znění účinné od 1. 1. 2026 do 31. 12. 2026*")


def test_get_provision_on_a_given_date_returns_that_version(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_provision("OZ", "2079", date="2027-01-01")

    assert "nově" in output


def test_get_provision_reports_a_unit_the_version_lacks(server: ModuleType, law_db: Path) -> None:
    output = server.get_provision("OZ", "§ 9999")

    assert output == (
        "89/2012 Sb. nemá ve znění účinném od 1. 1. 2026 do 31. 12. 2026 jednotku „§ 9999“."
    )


def test_get_provision_sees_rows_another_process_wrote_after_the_database_was_opened(
    server: ModuleType, law_db: Path
) -> None:
    server.get_provision("OZ", "§ 1")
    table = lancedb.connect(str(law_db)).open_table(indexer.TABLE_NAME)
    table.add([oz_row("oz26/par_9999", "9999", "Ustanovení z měsíční aktualizace.")])

    output = server.get_provision("OZ", "§ 9999")

    assert "Ustanovení z měsíční aktualizace." in output


def test_get_provision_explains_an_unknown_unit_label(server: ModuleType, law_db: Path) -> None:
    output = server.get_provision("OZ", "odstavec 2")

    assert output.startswith("Označení „odstavec 2“ nejmenuje paragraf")


def test_get_provision_lists_the_versions_when_none_is_effective(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_provision("OZ", "§ 1", date="2020-01-01")

    assert output.startswith("89/2012 Sb. nemá v databázi znění účinné k 1. 1. 2020.")


def test_get_provision_of_an_act_named_by_title_words_offers_the_act(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_provision("občanský zákoník", "§ 1")

    assert output.startswith("Akt „občanský zákoník“ v databázi není. Podle názvu")
    assert "**89/2012 Sb.**" in output


def test_get_provision_of_an_amendment_names_the_acts_it_amends(
    server: ModuleType, law_db: Path
) -> None:
    output = server.get_provision("270/2026 Sb.", "§ 1")

    assert output.startswith("Text aktu 270/2026 Sb. databáze nemá:")
    assert output.endswith("- **89/2012 Sb.** – Zákon občanský zákoník (cz/sb/2012/89)")


# ---------------------------------------------------------------------------
# provision_history
# ---------------------------------------------------------------------------

PURCHASE_CHANGE = UnitChange(
    OZ_ACT.act_id,
    UnitKind.PARAGRAPH,
    "2079",
    "2027-01-01",
    AMENDING_ACT.act_id,
    UnitChangeKind.AMENDED,
)


def test_provision_history_lists_the_changes_of_the_unit(server: ModuleType, law_db: Path) -> None:
    catalog = replace(ACT_CATALOG, unit_changes=[PURCHASE_CHANGE])
    SqliteMetadataStore(law_db / METADATA_FILE_NAME).replace_act_catalog(catalog)

    output = server.provision_history("OZ", "§ 2079")

    assert output.startswith("# Historie změn: 89/2012 Sb., § 2079")
    assert "- 1. 1. 2027 – změna: **270/2026 Sb.**" in output


def test_provision_history_over_older_metadata_advises_an_update(
    server: ModuleType, law_db: Path
) -> None:
    with sqlite3.connect(law_db / METADATA_FILE_NAME) as connection:
        connection.execute("DROP TABLE unit_change")
        connection.execute("PRAGMA user_version = 1")

    output = server.provision_history("OZ", "§ 2079")

    assert "law_update.py" in output


def test_provision_history_explains_an_unknown_unit_label(server: ModuleType, law_db: Path) -> None:
    assert server.provision_history("OZ", "odstavec 3").startswith("Označení „odstavec 3“")


# ---------------------------------------------------------------------------
# provision_references
# ---------------------------------------------------------------------------


def zok_reference_to_purchase() -> Reference:
    return Reference(
        UnitKind.PARAGRAPH,
        "12",
        OZ_ACT.act_id,
        UnitKind.PARAGRAPH,
        "2079",
        ReferenceKind.REFERENCE,
        "§ 2079 občanského zákoníku",
    )


def test_provision_references_lists_the_units_referring_to_the_provision(
    server: ModuleType, law_db: Path
) -> None:
    store = SqliteMetadataStore(law_db / METADATA_FILE_NAME)
    store.register(ZOK_ACT, ZOK_2026, references=(zok_reference_to_purchase(),))

    output = server.provision_references("OZ", "§ 2079", direction="incoming")

    assert output.startswith("# Odkazy na ustanovení: 89/2012 Sb., § 2079")
    assert "- **90/2012 Sb.** – Zákon o obchodních společnostech" in output


def test_provision_references_by_default_lists_what_the_provision_refers_to(
    server: ModuleType, law_db: Path
) -> None:
    store = SqliteMetadataStore(law_db / METADATA_FILE_NAME)
    store.register(ZOK_ACT, ZOK_2026, references=(zok_reference_to_purchase(),))

    output = server.provision_references("ZOK", "§ 12")

    assert output.startswith("# Odkazy z ustanovení: 90/2012 Sb., § 12")
    assert "- **89/2012 Sb.** – Zákon občanský zákoník: § 2079 („§ 2079" in output


def test_provision_references_refuses_an_unknown_direction(
    server: ModuleType, law_db: Path
) -> None:
    output = server.provision_references("OZ", "§ 2079", direction="dolů")

    assert output.startswith("Neplatný směr „dolů“")


def test_provision_references_over_older_metadata_advises_an_update(
    server: ModuleType, law_db: Path
) -> None:
    with sqlite3.connect(law_db / METADATA_FILE_NAME) as connection:
        connection.execute("DROP TABLE unit_reference")
        connection.execute("PRAGMA user_version = 2")

    output = server.provision_references("OZ", "§ 2079")

    assert "law_update.py" in output


def test_get_provision_counts_the_references_of_the_unit(server: ModuleType, law_db: Path) -> None:
    store = SqliteMetadataStore(law_db / METADATA_FILE_NAME)
    store.register(ZOK_ACT, ZOK_2026, references=(zok_reference_to_purchase(),))

    output = server.get_provision("OZ", "§ 2079")

    assert "Odkazy jednotky: 0 z ní, 1 na ni ze znění účinných ke dni" in output


# ---------------------------------------------------------------------------
# find_act, act_structure, changes_since, database_info
# ---------------------------------------------------------------------------


def test_find_act_lists_acts_matching_title_words(server: ModuleType, law_db: Path) -> None:
    output = server.find_act("obchodních korporacích")

    assert "- **90/2012 Sb.** – Zákon o obchodních" in output
    assert "89/2012" not in output


def test_find_act_lists_acts_of_the_catalog_outside_the_database(
    server: ModuleType, law_db: Path
) -> None:
    output = server.find_act("občanský zákoník")

    assert "Další akty, jejichž text databáze nemá" in output
    assert "- **270/2026 Sb.**" in output


def test_find_act_says_when_an_act_is_repealed(server: ModuleType, law_db: Path) -> None:
    catalog = replace(ACT_CATALOG, repeals=[Repeal(ZOK_ACT.act_id, "2030-01-01")])
    SqliteMetadataStore(law_db / METADATA_FILE_NAME).replace_act_catalog(catalog)

    output = server.find_act("ZOK")

    assert "; zrušen s účinností od 1. 1. 2030" in output


def test_find_act_on_an_invalid_date_explains_the_format(server: ModuleType, law_db: Path) -> None:
    assert server.find_act("OZ", date="zítra").startswith("Neplatné datum „zítra“")


def test_act_structure_shows_the_outline_of_the_version_effective_today(
    server: ModuleType, law_db: Path
) -> None:
    output = server.act_structure("OZ")

    assert output.startswith("# Členění: 89/2012 Sb. – Zákon občanský zákoník")
    assert "- ČÁST ČTVRTÁ RELATIVNÍ MAJETKOVÁ PRÁVA (§ 1721 – § 3014" in output


def test_changes_since_in_an_act_compares_its_units(server: ModuleType, law_db: Path) -> None:
    output = server.changes_since("2026-06-01", act="OZ", until="2027-06-01")

    assert output.startswith("# Změny 89/2012 Sb. od 1. 6. 2026 do 1. 6. 2027")
    assert "- změněné (1): § 2079" in output


def test_changes_since_in_an_act_names_the_amendments_of_each_version(
    server: ModuleType, law_db: Path
) -> None:
    output = server.changes_since("2026-06-01", act="OZ", until="2027-06-01")

    assert "- znění účinné od 1. 1. 2027, novely:\n  - **270/2026 Sb.**" in output


def test_changes_since_without_an_act_lists_versions_that_took_effect_until_today(
    server: ModuleType, law_db: Path
) -> None:
    output = server.changes_since("2025-12-31")

    assert output.startswith("# Znění, která nabyla účinnosti od 31. 12. 2025 do 1. 6. 2026 (2)")


def test_changes_since_refuses_a_start_after_the_end(server: ModuleType, law_db: Path) -> None:
    output = server.changes_since("2027-01-01", until="2026-01-01")

    assert output == "Počáteční den 1. 1. 2027 je po konečném dni 1. 1. 2026."


def test_database_info_counts_acts_and_versions(server: ModuleType, law_db: Path) -> None:
    output = server.database_info()

    assert "- akty: 2\n- znění: 3\n" in output
    assert output.endswith("- způsob hledání: vector")


# ---------------------------------------------------------------------------
# Spuštění z příkazové řádky
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ServerRun:
    transport: str
    port: int
    host: str = "127.0.0.1"


SERVER_SETTINGS = ("port", "host", "transport_security")


@pytest.fixture
def server_runs(monkeypatch: pytest.MonkeyPatch) -> list[ServerRun]:
    """Zaznamená spuštění serveru místo skutečného `FastMCP.run`.

    Argumenty se ověřují proti podpisu skutečné metody, takže volání, které by
    skutečný server odmítl, selže i tady. Nastavení serveru, které `main` mění,
    se po testu vrátí.
    """
    settings = mcp_law_server.mcp.settings
    for name in SERVER_SETTINGS:
        monkeypatch.setattr(settings, name, getattr(settings, name))
    runs: list[ServerRun] = []
    real_signature = inspect.signature(FastMCP.run)

    def run(server: FastMCP, *args: Any, **kwargs: Any) -> None:
        arguments = real_signature.bind(server, *args, **kwargs)
        arguments.apply_defaults()
        runs.append(
            ServerRun(arguments.arguments["transport"], server.settings.port, server.settings.host)
        )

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


def test_main_serves_over_sse_on_given_port(server_runs: list[ServerRun]) -> None:
    mcp_law_server.main(["--transport", "sse", "--port", "9123"])

    assert server_runs == [ServerRun("sse", 9123)]


def test_main_serves_over_sse_on_port_8765_by_default(server_runs: list[ServerRun]) -> None:
    mcp_law_server.main(["--transport", "sse"])

    assert server_runs == [ServerRun("sse", 8765)]


def test_main_serves_over_streamable_http(server_runs: list[ServerRun]) -> None:
    mcp_law_server.main(["--transport", "streamable-http"])

    assert server_runs == [ServerRun("streamable-http", 8765)]


def test_main_listens_on_the_given_host(server_runs: list[ServerRun]) -> None:
    mcp_law_server.main(["--transport", "streamable-http", "--host", "0.0.0.0"])

    assert server_runs == [ServerRun("streamable-http", 8765, "0.0.0.0")]


def allowed_hosts() -> list[str]:
    security = mcp_law_server.mcp.settings.transport_security
    assert security is not None and security.enable_dns_rebinding_protection
    return security.allowed_hosts


def allowed_origins() -> list[str]:
    security = mcp_law_server.mcp.settings.transport_security
    assert security is not None
    return security.allowed_origins


def test_main_accepts_only_local_host_names_on_any_interface_by_default(
    server_runs: list[ServerRun],
) -> None:
    mcp_law_server.main(["--transport", "streamable-http", "--host", "0.0.0.0"])

    assert allowed_hosts() == ["127.0.0.1:*", "localhost:*", "[::1]:*"]


def test_main_accepts_the_allowed_hosts_besides_the_local_ones(
    server_runs: list[ServerRun],
) -> None:
    mcp_law_server.main(
        ["--transport", "streamable-http", "--allowed-host", "law:8765", "--allowed-host", "nas:*"]
    )

    assert allowed_hosts()[-2:] == ["law:8765", "nas:*"]
    assert allowed_origins()[-2:] == ["http://law:8765", "http://nas:*"]


def test_main_takes_the_search_method_from_the_command_line(
    monkeypatch: pytest.MonkeyPatch, server_runs: list[ServerRun]
) -> None:
    monkeypatch.setattr(mcp_law_server, "SEARCH_METHOD", "jiny")

    mcp_law_server.main(["--search", "vector"])

    assert mcp_law_server.SEARCH_METHOD == "vector"


def test_main_takes_the_model_idle_minutes_from_the_command_line(
    monkeypatch: pytest.MonkeyPatch, server_runs: list[ServerRun]
) -> None:
    monkeypatch.setattr(mcp_law_server, "MODEL_IDLE_MINUTES", 15)

    mcp_law_server.main(["--model-idle-minutes", "60"])

    assert mcp_law_server.MODEL_IDLE_MINUTES == 60


def test_main_refuses_negative_model_idle_minutes(server_runs: list[ServerRun]) -> None:
    with pytest.raises(SystemExit):
        mcp_law_server.main(["--model-idle-minutes", "-1"])


def test_idle_release_waits_the_given_idle_minutes() -> None:
    release = mcp_law_server.idle_release(15)

    assert release is not None
    assert release.after == timedelta(minutes=15)


def test_zero_idle_minutes_keep_the_model_loaded() -> None:
    assert mcp_law_server.idle_release(0) is None


def test_main_refuses_an_unknown_search_method(server_runs: list[ServerRun]) -> None:
    with pytest.raises(SystemExit):
        mcp_law_server.main(["--search", "hadani"])
