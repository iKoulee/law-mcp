# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

An MCP (Model Context Protocol) server for semantic search over Czech law texts. It exposes three tools to Claude Code:
- `search_law` — semantic vector search over indexed paragraphs
- `get_paragraph` — direct lookup by paragraph number (§)
- `list_sources` — list indexed laws and paragraph counts

Two parsing pipelines feed into the same indexer:
- `.docx` (PSP format from psp.cz) → `chunker.py` → JSON → `indexer.py` → LanceDB → `mcp_law_server.py`
- `.html` (EUR-Lex format) → `chunker_html.py` → JSON → `indexer.py` → LanceDB → `mcp_law_server.py`

## Environment setup

Uses `uv` with Python 3.14+:

```bash
uv sync          # install dependencies
```

Dependencies: `lancedb`, `mcp`, `ollama`, `python-docx`, `beautifulsoup4`.

Requires a running Ollama instance with `nomic-embed-text` pulled:
```bash
ollama serve
ollama pull nomic-embed-text
```

## Common commands

**Parse a .docx into chunks JSON:**
```bash
uv run python src/chunker.py docs/legal/docx/Sb_2012_89_2026-01-01_IZ.docx \
  --prefix oz --output oz_chunks.json
```

**Parse an EUR-Lex HTML regulation into chunks JSON:**
```bash
# Download HTML from EUR-Lex (Czech version):
# https://eur-lex.europa.eu/legal-content/CS/TXT/HTML/?uri=CELEX:32014R0910
uv run python src/chunker_html.py docs/legal/html/eidas_910_2014.html \
  --prefix eidas --output docs/legal/chunked/eidas_chunks.json
```

**Index chunks into LanceDB:**
```bash
uv run python src/indexer.py oz_chunks.json --db ./law_db
# Multiple files at once:
uv run python src/indexer.py oz_chunks.json zok_chunks.json --db ./law_db
# Rebuild from scratch:
uv run python src/indexer.py oz_chunks.json --db ./law_db --recreate
# Verify parsing without calling Ollama:
uv run python src/indexer.py oz_chunks.json --dry-run
```

**Run the MCP server:**
```bash
uv run python src/mcp_law_server.py                    # stdio (default, for Claude Code)
uv run python src/mcp_law_server.py --transport sse --port 8765  # HTTP SSE
```

**Register with Claude Code** (`.claude/settings.json` or `~/.claude.json`):
```json
{
  "mcpServers": {
    "law": {
      "command": "python",
      "args": ["/absolute/path/to/src/mcp_law_server.py"],
      "env": { "LAW_DB_PATH": "/absolute/path/to/law_db" }
    }
  }
}
```

## Architecture

### chunker.py
Parses PSP-format `.docx` files into `Chunk` objects (one per `§`). Detection is **content-based** (text pattern matching), not style-based — works across all laws without per-file configuration. Key patterns: `^§\s*\d+[a-z]*\s*$` for paragraph markers, Czech keywords (`ČÁST`, `HLAVA`, `Díl`…) for hierarchy. The `Chunk` dataclass (`id`, `number`, `heading`, `text`, `breadcrumb`, `source`) is shared with `chunker_html.py`.

### chunker_html.py
Parses EUR-Lex HTML regulations (Czech language) into the same `Chunk` format. Uses BeautifulSoup to find `<div class="eli-subdivision" id="art_N">` for article boundaries, `<p class="oj-ti-section-1">` for KAPITOLA/ODDÍL headers (both use the same class — distinguished by text content), and flattens EUR-Lex's 4%/96% table layout for list items.

### indexer.py
Reads chunk JSON files, calls Ollama to compute embeddings in batches (`BATCH_SIZE=32`), and stores everything in a LanceDB table named `law_chunks`. Schema is dynamic — vector dimensions are determined by querying the model at runtime. Incremental indexing: skips chunks whose `id` already exists in the table. Skips § 3080 by default (it's a list of repealed laws, not substantive content).

### mcp_law_server.py
Lazy-initializes the LanceDB connection on first tool call. `search_law` converts the query to a vector via Ollama, runs cosine similarity search, and optionally filters by `source` with a SQL `LIKE` clause. `_distance` from LanceDB is cosine distance (0=identical), converted to similarity as `1 - distance` for display.

### law_db/
LanceDB vector database directory (not in git). Contains the `law_chunks` table with vectors + metadata.

### docs/legal/docx/
Source `.docx` files from psp.cz. Filename format: `Sb_{year}_{number}_{date}_IZ.docx`. Currently includes OZ (89/2012), ZOK (90/2012), ZŘS (292/2013 → actually 67/2013), and others.

### docs/legal/html/
Source HTML files downloaded from EUR-Lex. Currently: `eidas_910_2014.html` (nařízení eIDAS). Download URL format: `https://eur-lex.europa.eu/legal-content/CS/TXT/HTML/?uri=CELEX:{ID}`.

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LAW_DB_PATH` | `./law_db` | Path to LanceDB directory |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama API URL |
| `OLLAMA_MODEL` | `nomic-embed-text` | Embedding model name |
