"""
MCP server — vyhledávání v zákonech (LanceDB + embedding model z manifestu databáze).

Vystavuje Claude Code nástroje:
  - search_law(query, top_k, source_filter)  — sémantické vyhledávání
  - get_paragraph(number, source)             — načtení konkrétního §
  - list_sources()                            — seznam zaindexovaných zákonů

Konfigurace (env proměnné nebo .env soubor):
  LAW_DB_PATH     Cesta k LanceDB adresáři (výchozí: ./law_db)
  OLLAMA_HOST     URL Ollama API (výchozí: http://localhost:11434)
  OLLAMA_MODEL    Embedding model databáze bez manifestu (výchozí: nomic-embed-text).
                  Databáze s manifestem se čte modelem, kterým vznikla.
  LAW_DEVICE      Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)

Registrace v Claude Code (~/.claude.json nebo .claude/settings.json):
  {
    "mcpServers": {
      "law": {
        "command": "python",
        "args": ["/cesta/k/mcp_law_server.py"],
        "env": {
          "LAW_DB_PATH": "/cesta/k/law_db"
        }
      }
    }
  }
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import embedding_backends
import embedding_ollama
from embedding import QueryEmbedder
from embedding_backends import BackendSettings
from metadata_store import (
    METADATA_FILE_NAME,
    MissingManifestError,
    OutdatedManifestError,
    SqliteMetadataStore,
)

# ---------------------------------------------------------------------------
# FastMCP
# ---------------------------------------------------------------------------

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    print(
        "Chybí mcp balíček. Nainstaluj:\n  pip install mcp\nnebo:\n  pip install 'mcp[cli]'",
        file=sys.stderr,
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

DB_PATH = Path(os.getenv("LAW_DB_PATH", "./law_db"))
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "nomic-embed-text")
DEVICE = os.getenv("LAW_DEVICE")
TABLE_NAME = "law_chunks"

# ---------------------------------------------------------------------------
# Lazy inicializace DB (při prvním volání)
# ---------------------------------------------------------------------------

_db: Any = None
_table: Any = None
_embedder: QueryEmbedder | None = None


def _get_table() -> Any:
    """Lazy load LanceDB tabulky — inicializuje se při prvním dotazu."""
    global _db, _table

    if _table is not None:
        return _table

    try:
        import lancedb
    except ImportError as e:
        raise RuntimeError(f"Chybí závislosti: {e}\nNainstaluj: pip install lancedb") from e

    if not DB_PATH.exists():
        raise RuntimeError(
            f"LanceDB databáze neexistuje: {DB_PATH}\nSpusť nejdříve indexer.py pro vytvoření DB."
        )

    _db = lancedb.connect(str(DB_PATH))

    if TABLE_NAME not in _db.table_names():
        raise RuntimeError(f"Tabulka '{TABLE_NAME}' neexistuje v {DB_PATH}.\nSpusť indexer.py.")

    _table = _db.open_table(TABLE_NAME)
    return _table


def _get_embedder() -> QueryEmbedder:
    """Lazy připojení modelu pro dotazy — až při prvním hledání, jiné nástroje ho nepotřebují."""
    global _embedder

    if _embedder is None:
        _embedder = _connect_embedder()
    return _embedder


def _connect_embedder() -> QueryEmbedder:
    """Model, kterým databáze vznikla; u databáze bez manifestu model z prostředí."""
    settings = BackendSettings(ollama_host=OLLAMA_HOST, device=DEVICE)
    try:
        manifest = SqliteMetadataStore(DB_PATH / METADATA_FILE_NAME).manifest()
    except MissingManifestError:
        return embedding_backends.open_unverified(embedding_ollama.BACKEND, OLLAMA_MODEL, settings)
    except OutdatedManifestError as error:
        raise RuntimeError(f"{error} Přeindexuj ji: indexer.py --recreate") from error
    return embedding_backends.reopen(manifest.embedding, settings)


def _format_result(row: dict[str, Any], rank: int) -> str:
    """Formátuje jeden výsledek pro čitelný výstup do Claude kontextu."""
    lines = []

    # Hlavička
    heading_part = f" – {row['heading']}" if row.get("heading") else ""
    lines.append(f"### [{rank}] § {row['number']}{heading_part}")

    # Breadcrumb kontext
    if row.get("breadcrumb"):
        lines.append(f"*{row['breadcrumb']}*")

    # Text paragrafu
    lines.append("")
    lines.append(row["text"])

    # Metadata
    source = row.get("source", "")
    score = row.get("_distance")
    meta_parts = [f"zdroj: {source}"]
    if score is not None:
        similarity = 1 - score  # LanceDB vrací cosine distance, ne similarity
        meta_parts.append(f"relevance: {similarity:.2%}")
    lines.append(f"\n*{' | '.join(meta_parts)}*")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="law",
    instructions=(
        "Nástroje pro vyhledávání v českých zákonech (OZ, ZOK a dalších). "
        "Použij search_law pro sémantické vyhledávání, get_paragraph pro konkrétní §."
    ),
)


@mcp.tool()
def search_law(
    query: str,
    top_k: int = 5,
    source_filter: str = "",
) -> str:
    """
    Sémanticky vyhledej relevantní paragrafy v zákonech.

    Vrátí top_k nejrelevantnějších paragrafů k dotazu.
    Vhodné pro otázky jako "jak funguje promlčení", "podmínky kupní smlouvy",
    "práva vlastníka jednotky v SVJ", "elektronický podpis".

    Args:
        query: Dotaz přirozeným jazykem (česky nebo anglicky).
        top_k: Počet vrácených výsledků (výchozí 5, max 20).
        source_filter: Filtruj podle zdrojového souboru, např. "oz" nebo "zok".
                       Prázdný řetězec = hledej ve všech zákonech.
    """
    top_k = min(max(1, top_k), 20)

    try:
        table = _get_table()
        embedder = _get_embedder()
    except RuntimeError as e:
        return f"Chyba inicializace: {e}"

    try:
        # Generuj embedding pro dotaz
        query_vec = embedder.embed_query(query)

        # Vyhledej v LanceDB
        search = table.search(query_vec, vector_column_name="vector")

        if source_filter:
            search = search.where(f"source LIKE '%{source_filter}%'")

        results = (
            search.metric("cosine")
            .limit(top_k)
            .select(["id", "number", "heading", "text", "breadcrumb", "source"])
            .to_list()
        )

    except Exception as e:
        return f"Chyba vyhledávání: {e}"

    if not results:
        return f"Žádné výsledky pro dotaz: '{query}'"

    parts = [f"# Výsledky vyhledávání: '{query}'\n"]
    for i, row in enumerate(results, 1):
        parts.append(_format_result(row, i))
        parts.append("\n---\n")

    return "\n".join(parts)


@mcp.tool()
def get_paragraph(
    number: str,
    source_filter: str = "",
) -> str:
    """
    Načti konkrétní paragraf podle čísla.

    Args:
        number: Číslo paragrafu, např. "2079" nebo "1200".
        source_filter: Pokud je víc zákonů se stejným §, upřesni zdroj (např. "oz").
    """
    try:
        table = _get_table()
    except RuntimeError as e:
        return f"Chyba inicializace: {e}"

    try:
        where = f"number = '{number}'"
        if source_filter:
            where += f" AND source LIKE '%{source_filter}%'"

        results = (
            table.search()
            .where(where)
            .select(["id", "number", "heading", "text", "breadcrumb", "source"])
            .limit(5)
            .to_list()
        )
    except Exception as e:
        return f"Chyba dotazu: {e}"

    if not results:
        return f"§ {number} nebyl nalezen" + (f" v '{source_filter}'" if source_filter else "")

    parts = []
    for i, row in enumerate(results, 1):
        parts.append(_format_result(row, i))
    return "\n\n---\n\n".join(parts)


@mcp.tool()
def list_sources() -> str:
    """
    Zobraz seznam zaindexovaných zákonů a počty paragrafů.

    Užitečné pro zjištění co je dostupné v databázi.
    """
    try:
        table = _get_table()
    except RuntimeError as e:
        return f"Chyba inicializace: {e}"

    try:
        total = table.count_rows()
        rows = table.search().select(["source"]).limit(total).to_list()
    except Exception as e:
        return f"Chyba dotazu: {e}"

    # Spočítej paragrafy podle zdroje
    counts: dict[str, int] = {}
    for row in rows:
        src = row.get("source", "neznámý")
        counts[src] = counts.get(src, 0) + 1

    lines = [f"# Zaindexované zákony ({total} paragrafů celkem)\n"]
    for src, count in sorted(counts.items()):
        lines.append(f"- **{src}**: {count} paragrafů")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Spuštění
# ---------------------------------------------------------------------------


def main(arguments: list[str] | None = None) -> None:
    """Spustí MCP server s transportem zvoleným na příkazové řádce."""
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", choices=["stdio", "sse"], default="stdio")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(arguments)

    print(
        f"Spouštím MCP law server\n"
        f"  DB: {DB_PATH}\n"
        f"  Ollama: {OLLAMA_HOST} / {OLLAMA_MODEL}\n"
        f"  Transport: {args.transport}",
        file=sys.stderr,
    )

    if args.transport == "sse":
        # FastMCP.run() port nepřijímá, uvicorn ho čte z nastavení serveru.
        mcp.settings.port = args.port
        mcp.run(transport="sse")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
