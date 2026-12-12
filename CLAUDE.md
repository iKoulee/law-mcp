# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

An MCP (Model Context Protocol) server for semantic search over Czech law texts. It exposes six tools to Claude Code, each answering for the version (*znění*) effective on a day (today by default):
- `search_law` — search over the indexed units (vector, full-text or hybrid, chosen at start), optionally in one act
- `get_provision` — a whole unit (`§ 2079`, `čl. 5`, `příloha č. 2`, `preambule`) of an act
- `find_act` — find acts by citation, abbreviation or words of the title
- `act_structure` — the outline of an act (parts, titles, divisions… with their unit ranges)
- `changes_since` — versions that took effect between two days, and the units that changed in an act
- `database_info` — counts of acts and versions, the data date of each source and the search method

The pipeline that feeds the index reads e-Sbírka open data and is being extended to the whole Sbírka zákonů:
- e-Sbírka open data (SPARQL or the bulk dumps) → `esbirka_catalog.py` / `esbirka_load.py` → `chunker_esbirka.py` (+ data corrections from `corrections/`) → chunk file (format 3) → `indexer.py` → LanceDB (vectors, full-text terms) + SQLite → `mcp_law_server.py`

An older pipeline for EU law still produces chunk JSON, but the indexer does not accept its output (a bare list without act and version) until EUR-Lex support (phase 9):
- `.html` (EUR-Lex format) → `chunker_html.py` → JSON

The acts that used to come from `.docx` files are indexed from e-Sbírka with the whole Sbírka (phase 8); the `.docx` chunker, its sources and outputs were removed. The branch `legacy` (`v0.1.0`) keeps that pipeline and serves the old `law_db` built by it (a database without a manifest), which the server no longer reads.

The chunker (phase 1), the data model (phase 2), the embedding abstraction, the model evaluation tool with its corpus and query set, and the in-process backends over sentence-transformers and over ONNX Runtime are done, and the default model is decided: `BAAI/bge-m3` in the process over sentence-transformers (torch), for the indexer and the server alike, and `--max-chars` stays at 8000 (phase 3). For the initial load of the whole Sbírka, the nightly bulk dumps are read instead of SPARQL (phase 4): `esbirka_dump.py` streams a dump, `esbirka_version_dump.py` parses version records of dump 001, `esbirka_scope.py` selects the versions to vectorize, and `esbirka_load.py` composes their fragment trees from dumps 003 and 004 in a SQLite store and writes a chunk file per version. The monthly update runs the same steps over fresh dumps (phase 5): the indexer rewrites only the versions whose rows differ from their chunk files, computes a vector only for text the database does not have yet, and with the catalog of published versions written by `esbirka_load.py chunk` ends the validity of versions that left the scope (they stay as history) and deletes versions e-Sbírka withdrew. The server answers on a chosen day over a read-side library, finds acts by citation, abbreviation and title, and keeps the search method behind an abstraction (phase 6, first part). Its second part added full-text search over Czech stemmed terms, hybrid search, the measurement of the server's search methods and a working ANN index (`IVF_SQ`); vector search stays the default by measurement. A catalog of all acts (dumps 002 and 007) lets the server name acts it does not index and the amendments each version came from. A reranker (`bge-reranker-v2-m3`) was measured and not introduced: +0.02 to +0.03 nDCG@10 for a third of a second per query on a GPU and about 17 s on a CPU. The project is packaged as a container (phase 7): one Dockerfile in a CPU and a CUDA variant with the model inside, the database in a volume, the server over streamable HTTP, and `law_update.py` downloads the dumps and fills or updates the database in one command. The acts that used to be indexed from `.docx` are in that database from e-Sbírka, so the `.docx` pipeline was removed and Ollama stays an optional backend (phase 8). The decisions made so far, the open questions and the task list are in `docs/esbirka-integration.md` — read it before working on anything related to e-Sbírka, embeddings, updates or packaging, and keep its task list current.

## Development rules

These rules are mandatory for all new and changed code. They follow Robert C. Martin (*Clean Code*, *Agile Software Development: Principles, Patterns, and Practices*) and Michael Feathers (*Working Effectively with Legacy Code*).

### Test-driven development

Work in red → green → refactor cycles:

1. **Red** — write one small test for the next piece of behavior and run it to see it fail for the expected reason.
2. **Green** — write the minimum production code that makes it pass.
3. **Refactor** — clean up production code and tests while everything stays green.

- Write no production code unless a failing test requires it. A bug fix starts with a test that reproduces the bug.
- Add one behavior per cycle. Do not write several tests ahead of the code.
- Refactor only on green, and never change behavior and structure in the same step.
- Tests live in `tests/`, mirror the module they cover (`tests/test_chunker_esbirka.py`) and run with `uv run pytest`. `src/` and `tools/` are on the import path (see `[tool.pytest.ini_options]` in `pyproject.toml`).
- Tests are fast, independent, repeatable, self-validating and written just before the code (F.I.R.S.T.). They must pass offline: no SPARQL endpoint, no EUR-Lex, no Ollama, no model download. An autouse fixture in `tests/conftest.py` fails any test that opens a network connection. Use small recorded responses in `tests/fixtures/` (`FakeSparqlClient` replays them in place of the SPARQL endpoint: the `oz_client` and `oz_catalog` fixtures for the civil code, `sparql_client.respond_with_recording(...)` for other recordings, also those of Cellar; `FakeCellar`, the `cellar` fixture, serves Formex packages in place of Cellar; `formex_fixture(name)` reads the files of a Formex package excerpt in `tests/fixtures/formex/` and `formex_zip(target, files)` packs files into a zip in the given order; the `endpoint` fixture fakes `urlopen` only for `HttpSparqlClient` tests), a fake in place of the embedding model and a real LanceDB and a real SQLite file in `tmp_path`. The model fakes: the `model` fixture is a connected `EmbeddingModel` over `FakeEncoder` (a deterministic hash-based vector; the `encoder` fixture shows what it embedded), the `ollama_server` fixture replaces `ollama.Client` and `urlopen` with `FakeOllamaServer` for code that connects to Ollama itself (the Ollama encoder, the indexer CLI, the server), and the `sentence_transformers` fixture puts `FakeSentenceTransformers` in place of the libraries `sentence_transformers`, `huggingface_hub` and `torch` (`FakeSentenceModel` is the loaded model), and the `onnx_libraries` fixture puts `FakeOnnxLibraries` in place of `onnxruntime`, `tokenizers` and `huggingface_hub` (with a snapshot of a model repository in `tmp_path`, `FakeOnnxSession` as the graph and `FakeTokenizer`), so the in-process backends are tested without their libraries being installed.
- One concept per test, arranged as arrange → act → assert, named after the behavior (`test_group_heading_ends_at_next_structural_element`). Test code is held to the same quality standard as production code.

**The HTML chunker is tested only for its article label** (`chunker_html.py`, `tests/test_chunker_html.py`); its parsing has no tests. The e-Sbírka modules (`esbirka_*.py`, `chunker_esbirka.py`) were written under TDD. `tools/compare_chunks.py` and `indexer.py` are covered by characterization tests that pin their behavior as it is; tests named `known_defect` pin behavior that is wrong and must be changed together with its fix. Treat untested code as legacy code in Feathers's sense. Before changing any of it:

1. Identify the change point and find or introduce a **seam** — a place where behavior can be replaced without editing the code under test (a parameter, a `Protocol`, an injected collaborator).
2. Pin the current behavior with **characterization tests**, including behavior that looks wrong.
3. Only then make the change under TDD.

### SOLID

- **Single responsibility** — a module or class has one reason to change. Fetching (HTTP, SPARQL, files), composing chunks, computing embeddings, storage and MCP presentation are separate responsibilities. A CLI `main()` only parses arguments and wires objects together.
- **Open/closed** — a new law source or a new embedding backend is added as a new implementation of an existing abstraction, not by adding branches to the indexer or the server.
- **Liskov substitution** — every chunk source produces chunks that honor the same contract. A subclass such as `EsbirkaChunk` must work wherever `Chunk` is accepted; code must not branch on the concrete type.
- **Interface segregation** — keep abstractions small and client-specific (`typing.Protocol` with one or two methods). A client must not depend on methods it does not call.
- **Dependency inversion** — policy code (indexing, search, change detection) depends on abstractions; concrete details (Ollama, LanceDB, `urllib`, the filesystem) are constructed at the composition root and injected. Injected dependencies are also the seams tests need.

### Clean Code

- **Names** reveal intent and are pronounceable and searchable. No abbreviations or single letters outside short comprehensions. Use one word per concept and the domain vocabulary of the source (`version` for *znění*, `fragment`, `act`).
- **Functions** are small, do one thing and stay at one level of abstraction. Prefer at most three arguments; group related ones into a dataclass. No boolean flag arguments. Separate commands from queries and avoid hidden side effects.
- **Guard clauses** instead of nested conditionals.
- **No magic values** — literals with domain meaning become named constants.
- **Errors** are raised as exceptions, not returned as codes or `None`. Catch them only at the boundary (CLI, MCP tool) and translate them into a user-facing message there.
- **Comments** explain why, never what. No commented-out code and no dead code.
- **No duplication** — extract shared logic instead of copying it between pipelines.
- **Boy Scout rule** — leave each file you touch a little cleaner than you found it, in a separate refactoring step.
- **Language convention** — identifiers are English; docstrings, comments and user-facing messages are Czech, as in the existing code.
- All functions and methods carry complete type hints.

### Definition of done

A change is done when its tests were written first and pass with `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy` are clean, no test needs the network, the rules above hold for every line touched, and the task list in `docs/esbirka-integration.md` reflects the new state.

## Environment setup

Uses `uv` with Python 3.14+:

```bash
uv sync          # install dependencies
```

Dependencies: `lancedb`, `mcp`, `ollama`, `numpy`, `beautifulsoup4`.

The default embedding model, `BAAI/bge-m3`, runs in the process over sentence-transformers. Its libraries are an optional dependency, so that CI and the tests do not have to install torch; indexing and serving a database built with the default model need the extra:
```bash
uv sync --extra sentence-transformers   # brings torch (from PyPI, with CUDA); the default backend
uv sync --extra sentence-transformers --extra cpu   # the same with torch without the CUDA libraries
uv sync --extra onnx                    # ONNX Runtime and tokenizers, no torch
```
The extras `cpu` (torch from `https://download.pytorch.org/whl/cpu`) and `cuda` (torch from PyPI) conflict; without either torch comes from PyPI. The image takes one of them (see Container).

Ollama is needed only for `--backend ollama` (and for a server over a database built with it):
```bash
ollama serve
ollama pull nomic-embed-text
```

## Common commands

**Run the tests:**
```bash
uv run pytest                                   # whole suite, offline
uv run pytest tests/test_chunker_esbirka.py -k group_heading
```

**Lint and format** (configuration in `[tool.ruff]` in `pyproject.toml`):
```bash
uv run ruff check .                             # lint
uv run ruff format .                            # format in place
uv run mypy                                     # strict type check of src/, tools/ and tests/
```

mypy runs in strict mode (`[tool.mypy]` in `pyproject.toml`). LanceDB has no type information, so its imports are `Any`. Prefer a `cast` or a precise annotation over `# type: ignore`; when an ignore is unavoidable, give its error code and say why on the line above.

GitHub Actions (`.github/workflows/ci.yml`) runs four jobs, `ruff check` + `ruff format --check`, `mypy`, `pytest` and a `docker build` of the image's dependency stage (`--target build`, without the model), on every pull request and on pushes to `main`.

**Branches:** `main` is the development branch. `legacy` (tagged `v0.1.0`) is the last state in which the `.docx` + Ollama pipeline works as a whole; it takes fixes of that pipeline only, through pull requests. `main` no longer holds the `.docx` chunker and its files (removed in phase 8).

**Parse an EUR-Lex HTML regulation into chunks JSON:**
```bash
# Download HTML from EUR-Lex (Czech version):
# https://eur-lex.europa.eu/legal-content/CS/TXT/HTML/?uri=CELEX:32014R0910
uv run python src/chunker_html.py docs/legal/html/eidas_910_2014.html \
  --prefix eidas --output eidas_chunks.json
```

**Build chunks from e-Sbírka open data (needs network):**
```bash
# Act is given as collection/year/number; --date selects the version effective on that day (default: today)
uv run python src/chunker_esbirka.py sb/2012/89 --output oz_chunks.json
# Treaties (collection sm), the Constitution and acts with attachments work the same way;
# --max-chars sets the limit above which a unit is split (default 8000); it covers
# the heading lines and the text of the unit, not the footnotes appended to the embed text
uv run python src/chunker_esbirka.py sm/2000/1 --max-chars 4000
# Data corrections of the act are read from corrections/<act>.toml; --corrections DIR overrides the directory
```

**Count the acts, versions and units in scope of the initial load (needs the 180 MB dump 001):**
```bash
curl -O https://opendata.eselpoint.gov.cz/datove-sady-esbirka/001PravniAktZneni.json.gz
uv run python src/esbirka_scope.py 001PravniAktZneni.json.gz --date 2026-12-02
```

**Load the whole Sbírka from the bulk dumps** (needs dumps 001, 003 and 004, about 1.9 GB together; no SPARQL):
```bash
# Download into one directory under the names e-Sbírka publishes them with
for d in 001PravniAktZneni 003PravniAktZneniFragment 004PravniAktFragment; do
  curl -o dumps/$d.json.gz https://opendata.eselpoint.gov.cz/datove-sady-esbirka/$d.json.gz
done
# Keep the versions in scope on the day with their nodes and texts (replaces the store)
uv run python src/esbirka_load.py import dumps --store esbirka/fragments.sqlite --date 2026-12-02
# Write one chunk file (format 3) per stored version; --max-chars and --corrections as in chunker_esbirka.py.
# Versions without text, without units or with two units on one node path are skipped and named on stderr.
# Chunk files of versions no longer in the store are deleted from the output; the catalog of all
# published versions goes to --catalog (default esbirka/catalog.json).
uv run python src/esbirka_load.py chunk --store esbirka/fragments.sqlite --output esbirka/chunks
# Index them; the same three commands over fresh dumps are the monthly update
uv run python src/indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json
# The catalog of all acts and their amendments (dumps 002 and 007, 25 MB) for acts the index lacks:
uv run python src/esbirka_load.py acts dumps --output esbirka/acts.json
uv run python src/indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json --acts esbirka/acts.json
```

**Fill or update the database with one command** (downloads the dumps 001, 002, 003, 004 and 007 that changed since the last run, then import, chunk, acts, the EU acts of `eurlex_acts.toml` from Cellar and the indexer over both sources as above):
```bash
uv run python src/law_update.py --work esbirka --db ./law_db              # work directory: dumps/, fragments.sqlite, chunks/, catalogs
uv run python src/law_update.py --device cuda                             # index on the GPU
uv run python src/law_update.py --no-download --allow-withdrawals 40      # dumps already in esbirka/dumps
uv run python src/law_update.py --no-eurlex                               # without Cellar; the EU versions in the database stay
uv run python src/law_update.py --eurlex-acts my_acts.toml                # another list of EU acts (work directory esbirka/eurlex)
```

**Load the EU acts of `eurlex_acts.toml` from Cellar** (needs network; Formex packages are cached, a second run downloads nothing):
```bash
# Metadata of all listed acts first (all or nothing), then the Formex packages of the versions in scope
uv run python src/eurlex_load.py --work esbirka/eurlex          # formex/, chunks/, catalog.json, acts.json
uv run python src/eurlex_load.py --acts my_acts.toml --date 2026-12-02 --max-chars 8000
uv run python src/indexer.py esbirka/chunks/*.json esbirka/eurlex/chunks/*.json --db ./law_db \
  --catalog esbirka/catalog.json --catalog esbirka/eurlex/catalog.json \
  --acts esbirka/acts.json --acts esbirka/eurlex/acts.json
```

**Compare two chunk files of the same act:**
```bash
uv run python tools/compare_chunks.py esbirka/chunks/sb_2012_89_2026-01-01.json \
  esbirka/chunks/sb_2012_89_2027-01-01.json
```

**Measure an embedding model on the evaluation corpus** (needs Ollama; writes a new record to `evaluation/results/<model>/`):
```bash
PYTHONPATH=src uv run python tools/evaluate_embedding.py --model bge-m3 \
  --license MIT --hardware "RTX 4070 12 GB"
# A model that expects prefixes is measured with them and without them:
PYTHONPATH=src uv run python tools/evaluate_embedding.py --model nomic-embed-text \
  --query-prefix "search_query: " --document-prefix "search_document: " \
  --license Apache-2.0 --hardware "RTX 4070 12 GB"
# A model loaded into the process from Hugging Face (needs the extra sentence-transformers):
PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
  --model intfloat/multilingual-e5-small --device cuda \
  --query-prefix "query: " --document-prefix "passage: " \
  --license MIT --hardware "RTX 4070 12 GB"
# A search method of the server (vector, fulltext, hybrid) over a temporary database built by the indexer:
PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
  --model BAAI/bge-m3 --device cuda --search hybrid --license MIT --hardware "RTX 4070 12 GB"
```

**Index chunks into LanceDB** (only format 2 and 3 files written by `chunker_esbirka.py` and `esbirka_load.py`; the default model is `BAAI/bge-m3` over sentence-transformers in the revision it was measured in):
```bash
uv run python src/indexer.py oz_chunks.json --db ./law_db
# On the GPU (about twenty times faster than the CPU):
uv run python src/indexer.py oz_chunks.json --db ./law_db --device cuda
# Multiple files at once:
uv run python src/indexer.py oz_chunks.json zok_chunks.json --db ./law_db
# Indexing again rewrites only versions that changed and embeds only text the database does not have;
# --catalog (from esbirka_load.py chunk) updates the validity of versions missing in the input
# and deletes versions the catalog no longer lists:
uv run python src/indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json
# Rebuild from scratch (required for a database built in an older schema or with another model):
uv run python src/indexer.py oz_chunks.json --db ./law_db --recreate
# Skip units of an act (ACT:UNIT:NUMBER; default cz/sb/2012/89:paragraf:3080, bare --skip skips nothing):
uv run python src/indexer.py oz_chunks.json --skip cz/sb/2012/89:paragraf:3080
# Another model, backend or Ollama host:
uv run python src/indexer.py oz_chunks.json --backend ollama --model bge-m3 --ollama-host http://localhost:11434
# Another model in the process, or another revision (a commit, a branch or a tag) of the default one:
uv run python src/indexer.py oz_chunks.json --model intfloat/multilingual-e5-small
uv run python src/indexer.py oz_chunks.json --revision main
# The same model without torch (extra onnx, CPU only; the repository must hold onnx/model.onnx):
uv run python src/indexer.py oz_chunks.json --backend onnx --model BAAI/bge-m3
# Abbreviations of acts the server finds them by (default: aliases.toml in the repository):
uv run python src/indexer.py oz_chunks.json --aliases my_aliases.toml
# Verify parsing without connecting the model:
uv run python src/indexer.py oz_chunks.json --dry-run
```

**Run the MCP server:**
```bash
uv run python src/mcp_law_server.py                    # stdio (default, for Claude Code)
uv run python src/mcp_law_server.py --transport sse --port 8765  # HTTP SSE
uv run python src/mcp_law_server.py --transport streamable-http  # HTTP at http://127.0.0.1:8765/mcp
# Listening on every interface accepts only the Host headers localhost/127.0.0.1/[::1] and the allowed ones
uv run python src/mcp_law_server.py --transport streamable-http --host 0.0.0.0 --allowed-host law:8765
uv run python src/mcp_law_server.py --search hybrid    # search method: vector (default), fulltext, hybrid; or LAW_SEARCH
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
A server running over HTTP (the container) is registered by its URL: `{"mcpServers": {"law": {"type": "http", "url": "http://localhost:8765/mcp"}}}`, or `claude mcp add --transport http law http://localhost:8765/mcp`.

**Container** (`Dockerfile`, `compose.yaml`; the database and the work directory of the update live in `${LAW_DATA:-./data}`, mounted at `/data`):
```bash
docker build -t legal-mcp:cpu .                                  # torch without CUDA: the server and the monthly update
docker build --build-arg TORCH_VARIANT=cuda -t legal-mcp:cuda .  # torch with CUDA: the initial load on the GPU
docker compose --profile gpu run --rm index-gpu    # initial load: law_update.py --device cuda (needs the NVIDIA Container Toolkit)
docker compose up -d law                           # server at http://localhost:8765/mcp
docker compose --profile update run --rm update    # monthly update on the CPU; the running server sees it
docker compose restart law                         # after --recreate or another model
# stdio instead of HTTP, one container per session:
docker run -i --rm -v ./data:/data legal-mcp:cpu python src/mcp_law_server.py
```

## Architecture

### chunk.py
The `Chunk` dataclass (`id`, `number`, `heading`, `text`, `breadcrumb`, `source`, `char_count`, `to_embed_text()`), extended by `UnitChunk` and by `chunker_html.ArticleChunk`. `unit_label()` gives the label in the embed text (`§ N`); `ArticleChunk` overrides it with `Článek N`. It lived in the `.docx` chunker until phase 8. `UnitChunk` adds the fields every source fills the same way: `eli`, `citation`, `group_heading`, `divisions` (the structural ancestors the breadcrumb is made of, as `Division`s), `valid_from`/`valid_to`, `content_hash`, `footnotes`, `unit`, `label` and `part`/`part_count`; its embed text is `embed_header()` (breadcrumb, group heading, label with heading), the text and the footnotes under `FOOTNOTES_HEADING`, and `sealed()` returns the chunk with the SHA-256 of its embed text as `content_hash`. `EsbirkaChunk` extends it. `breadcrumb(divisions)` joins the titles of the divisions with ` > `, and `require_unique_ids(chunks)` raises `DuplicateChunkIdError` for two chunks of a version with the same id; both chunkers use them.

### chunker_html.py
Parses EUR-Lex HTML regulations (Czech language) into the same `Chunk` format. Uses BeautifulSoup to find `<div class="eli-subdivision" id="art_N">` for article boundaries, `<p class="oj-ti-section-1">` for KAPITOLA/ODDÍL headers (both use the same class — distinguished by text content), and flattens EUR-Lex's 4%/96% table layout for list items.

### law_model.py
Source-independent model: `Act`, `ActVersion` (one *znění* and the day it was retrieved), `UnitKind` (`paragraf`, `clanek`, `preambule`, `priloha`, `oduvodneni` for a recital of an EU act), `UnitRef` (a unit of an act regardless of version and part, parsed from `ACT:UNIT:NUMBER` and written back the same way by `str()`), `Division` (a structural element: node path, label such as `HLAVA II` and heading; `title` joins them), `OutlineEntry` (a division with its depth, first and last unit label and unit count), `Manifest` (schema version, the `EmbeddingProfile` the database was built with and the `analyzer` of its full-text terms) and `SCHEMA_VERSION` (5). `Act` carries the `title` (empty when the source has none), `ActVersion.is_effective_on(day)` says whether a version is in force on a day, and `effective_version(versions, day)` picks the one in force (a consolidated version before the promulgated text, the latest start first). The identifiers `act_id` (`cz/sb/2012/89`) and `version_id` (`cz/sb/2012/89/2026-01-01`) are assigned by the source module and are opaque everywhere else.

### chunk_file.py
The chunk file of one version, format 3: `{"format_version": 3, "act": {…}, "version": {…}, "chunks": […]}`; format 3 added the act's `title` and the chunks' `divisions`. Format 2 is still read (the title is empty). `chunk_records(chunks)` turns chunks into the records of the file, each with its `embed_text`, and `remove_stale_chunk_files(directory, pattern, kept)` deletes the chunk files (names matching the source's `CHUNK_FILE_NAME`) a run did not write, so a directory holds exactly the versions in scope. `read_chunk_file` raises `ChunkFileError` for a bare list (the output of `chunker_html.py`, formerly also of the `.docx` chunker) and for another format version.

### metadata_store.py
`SqliteMetadataStore` over `<db>/metadata.sqlite` with the tables `manifest` (a single row: schema version, the columns of the embedding profile and the text analyzer), `act` (with its title), `version`, `division` (the outline of each version), `alias` (abbreviations of acts), `catalog_act` (every act of the source, indexed or not) and `amendment` (amending act, amended act, day the change took effect). A manifest written by another schema version raises `OutdatedManifestError`, a missing one `MissingManifestError`. Policy code depends on the protocols `ManifestStore` (`manifest()`, `reset(manifest)`), `VersionRegistry` (`register(act, version, outline)`, which replaces the record of a known act and version together with its outline) and `KnownVersions` (`versions_from(source_system)`, `update(version)`, `remove(version_id)`, which also forgets an act left without versions); the readers `acts()`, `versions(act_id)`, `outline(version_id)`, `aliases()`, `versions_starting_between(after, until)`, `versions_effective_on(day)`, `version_count()` and `data_dates()` (the oldest day of retrieval per `source_system`) , the catalog readers `catalog_acts()`, `amendments_of(act_id)` (the amendments that changed an act) and `amendments_by(act_id)` (what an amendment changed), and the commands `replace_aliases(aliases)` and `replace_act_catalog(catalog)` (which replaces only the catalog of its own `source_system`; an amendment belongs to the source whose catalog lists its amending or amended act) exist only on the concrete class (the server's `LawLibrary` names the readers it needs in its own protocol). The columns are ready for EUR-Lex (`source_system`, `source_key`, nullable `collection`/`year`/`number`).

### sparql_client.py, esbirka_catalog.py, esbirka_model.py, esbirka_markup.py
`sparql_client` knows no source: `SparqlClient` is a one-method `Protocol` (`select(query) -> rows`) and `HttpSparqlClient(endpoint)` posts to the endpoint it is given. The public e-Sbírka endpoint (`https://opendata.eselpoint.gov.cz/sparql`, no registration) is `esbirka_catalog.SPARQL_ENDPOINT`. `EsbirkaCatalog(client)` returns an act as `Act` (with its citation), its versions (*znění*) and the fragment tree of one version (a version for which the endpoint returns no fragment, or no fragment with text, raises `EmptyVersionError`); `pick_version` picks the consolidated version effective on a day and falls back to the promulgated text (`…/0000-00-00`, the only version treaties have). What the catalog cannot find (an unknown act, a day without an effective version, an empty version) raises `CatalogError`; the chunker CLI reports only that as a user error, so a `KeyError` from a malformed row still fails with a traceback. `esbirka_markup` turns fragment markup into text (tables become `cell | cell` lines) and finds footnote references. `esbirka_model` holds `Version`, `Fragment` and `EsbirkaChunk`, turns an IRI into an identifier (`eli_id`, the IRI without the common `…/eli/` start) and a `Version` into an `ActVersion` (`act_version`).

### chunker_esbirka.py
Composes chunks from one version's fragment tree, ordered by hierarchy path (fragment paths do not always follow the tree). A chunk unit is a `Paragraf` or `Clanek` with its descendants, a contiguous run of `Preambule` fragments, or a `Block_Priloha` without articles (label and number from `Hlavicka_priloha`, heading from the title right below it). A `Block_Priloha_Norma` (the treaty text attached to an MZV notice) is a structural container named by its `Nadpis` lines. The heading is the unit's direct `Nadpis_pod`, the breadcrumb comes from structural ancestors (`Cast`, `Hlava`, `Dil`, `Oddil`, `Pododdil`, `Block_Priloha_Norma`), `Nadpis_nad` is a separate group heading (an own heading also becomes the group heading of the following paragraphs without one), and the texts of referenced footnotes (`PPC`) go to `footnotes` and the end of the embed text. `EsbirkaChunk` extends `UnitChunk` with `act`, `fragment_ids` and `corrections`. The chunk `id` is the version id plus the node path of the fragment the unit starts with (`cz/sb/2012/89/2026-01-01/dokument/norma/…/par_30`); two units sharing a node path raise `chunk.DuplicateChunkIdError`. `build_chunks` applies the act's data corrections to the composed units before splitting them. `main()` is the composition root and accepts an injected catalog and the current day; it reads the corrections, reports how many were applied, warns about those that were not, and writes a format 3 chunk file. The SPARQL endpoint has no predicate for the act's title, so its chunk files carry an empty one. It exits with an error before writing when the catalog refuses the version or when no chunk was built, so it never overwrites its output with an empty file.

### esbirka_corrections.py, corrections/
Exceptions to the chunker's rules are data, not code: `corrections/<act>.toml` (e.g. `corrections/sb/2004/235.toml`) lists `[[correction]]` tables with `id`, `target` (a unit label such as `§ 57`, unique in the act), `operation`, `expect`, `reason` and `found`. `TomlCorrections(root).for_act(act)` parses and validates them (`CorrectionError` names the file and the correction). `apply_corrections(units, corrections)` applies a correction only to a single target whose state matches `expect`, so a correction goes stale instead of damaging data when the source changes; `review_corrections(corrections, chunks)` reports each one as applied, stale, missing or ambiguous. Operations are a closed set registered in `_OPERATIONS` (so far only `clear_group_heading`); a new kind of correction is a new operation with tests, never an `if` for one act in the chunker. `EsbirkaChunk.corrections` lists the ids applied to a chunk.

### unit_splitting.py
Splits a unit whose heading lines and text would exceed `--max-chars` into parts of whole subsections; a subsection over the limit is split by its letters and points, and a single node over the limit (a table in an attachment) is split by its lines, repeating the table header (`header_lines`) in every part. It knows no source: `split_into_parts` takes any `SplittableNode` (`depth`, `text`, `header_lines`, `with_text`), such as the e-Sbírka `Fragment`. `plan_parts(content, members, text_limit)` turns the pieces into `PlannedPart`s (content, members, number, count): the members outside the content (headings) belong to the first part, so its footnotes come with it; `part_id(unit_id, part)` is the unit id, with `#k` for a part of a split unit. Parts get the id `<id>#<k>`. `chunk_parts(PlannedPart.whole(content, members), max_chars, make_chunk)` is what both chunkers call: the chunk of the whole unit when its `embed_header()` and text fit `max_chars` (`MAX_CHUNK_CHARS`, 8000), else one chunk per part, the text limit being `max_chars` less the header of the whole unit. The footnotes a part refers to are appended to its embed text and are not counted, so an embed text can be longer than the limit.

### esbirka_dump.py, esbirka_version_dump.py, esbirka_scope.py
The bulk dumps (<https://opendata.eselpoint.gov.cz/datove-sady-esbirka/>, gzipped JSON, CC0) are one object with the array `položky`. `iter_dump_items` reads it in blocks and yields one record at a time, so a dump of tens of GB never sits in memory. `version_record_from_item` turns a record of dump 001 (PravniAktZneni) into a `VersionRecord`: the `Version`, act, title, collection, subtype, act kind (`NOPRAKT`, `CISTNOV` pure amendment, `SMISNOV` mixed), publication state, repeal date and a `UnitCount` computed from the fragment IRIs (`par_…`, `cl_…`, `priloha_…`, units nested in another unit not counted). `published_versions` keeps the records in the state `PUBLIKOV`; `select_versions` keeps published versions of acts in `sb`/`sm` with a legal-regulation or international-act subtype, no pure amendments and no acts repealed by the day; act-level facts come from the latest version, because the dump repeats them per version and they disagree. Per act it takes the version effective on the day (the promulgated one only for acts without consolidated versions) and all later consolidated versions. `summarize` and `main()` report the counts per collection and subtype.

### esbirka_fragments.py, esbirka_fragment_dump.py, esbirka_fragment_store.py, esbirka_load.py, esbirka_act_dump.py, act_catalog.py
A version tree comes from two sources that yield the same `RawFragment`s (node IRI, hierarchy, kind, fragment id, citation, markup): the SPARQL catalog and the fragment store built from the dumps. `esbirka_fragments.fragment_tree(version, raw_fragments, no_text_hint)` turns them into `Fragment`s in document order and raises `EmptyVersionError` for a version without any fragment or text; `CatalogError` and `EmptyVersionError` live there for both sources. `esbirka_fragment_dump` parses a node of dump 003 (`DumpNode`: document, IRI, hierarchy, citation, fragment id) and a text of dump 004 (`DumpText`: fragment id, kind, markup). `SqliteFragmentStore` (`fragments.sqlite`, a working copy of the input that can be rebuilt from the dumps) keeps every published version of dump 001 with its validity (`add_published`, `published()`, which raises `MissingStoreError` for a store built before the table existed; the `chunk` command reads it first, so such a store is refused before anything is written), the selected versions (`add_versions`), only their nodes (`add_nodes`, matched by the document id, because one version IRI can have documents in several publication states) and only the texts those nodes refer to (`add_texts`); `versions()` lists them as `SelectedVersion`s with the act's citation and title (dump 001 `akt-název-vyhlášený`; a store built before the title column existed raises `MissingStoreError`) and `fragments(version)` joins nodes and texts. A store that was never filled raises `MissingStoreError`. `esbirka_load.import_dumps(store, DumpFiles, day)` refills the store (it checks all three dumps exist before it resets anything); `chunk_versions(source, output, ChunkSettings)` writes `<collection>_<year>_<number>_<version date>.json` for each version with `build_chunks` and `chunk_file` from `chunker_esbirka`, skips a version without text, without units or with a duplicate chunk id (`SkippedVersion` with the reason), reviews the data corrections of every version and deletes chunk files of other versions from the output (only names matching `CHUNK_FILE_NAME`), so the directory holds exactly the versions in scope. `version_catalog(published)` turns the published versions into the catalog the `chunk` command writes for the indexer. The `acts` command writes the catalog of all acts: `esbirka_act_dump.act_catalog_from_dumps(directory)` reads every act with its citation and title from dump 002 (`act_from_item`) and the amendments from the consolidation links of dump 007 (`amendments_from_items`: the amended act is the act of the target fragment, else of the source fragment; links of an act to itself are skipped; deduplicated triples), and `act_catalog.write_act_catalog` stores the `ActCatalog` as JSON (`format_version` 1; `read_act_catalog` raises `ActCatalogFileError` for another shape). A test checks on treaty 1/2000 that the dumps give the same fragment tree and the same chunk file as the recorded SPARQL responses.

### eurlex_acts.py, eurlex_acts.toml, eurlex_model.py
The EU acts to index are listed by CELEX number in `eurlex_acts.toml` (`DEFAULT_ACT_LIST_FILE`); `read_act_list(path)` returns them in their order and raises `ActListError` for invalid TOML, a missing `acts` list, an empty list, a number that is not the CELEX of a regulation, directive or decision, and a duplicate. `eurlex_model` gives an EU act its identity: `act_id(eli)` (`http://data.europa.eu/eli/reg/2014/910/oj` → `eu/reg/2014/910`; any other ELI raises `CellarError`), `consolidated_version_id(act, valid_from)` and `official_journal_version_id(act)` (`…/oj`), `citation_from_title(eli, title)` (the kind of act from the ELI through `KIND_NAMES` and the act's own number as its Czech title writes it: `nařízení (EU) č. 910/2014`, `směrnice 2002/58/ES`; a kind outside `KIND_NAMES` or a title without the number raises `CellarError`) `version_eli(version_id)` (`…/eli/reg/2014/910/2024-10-18`; the text of the Official Journal has the work ELI), `eli_path(version_id)` (the version id without `eu/`) and `describe_act(cellar_act)`, the `Act` with `source_system` `eurlex` (`SOURCE_SYSTEM`), the CELEX as `source_key`, no collection and the title with its spaces normalized (Cellar uses non-breaking ones) and without the note on EEA relevance.

### eurlex_catalog.py
`CellarCatalog(client)` reads EU acts from Cellar (`SPARQL_ENDPOINT`) through a `SparqlClient`, every query anchored on exact CELEX literals (a CELEX with other characters than `[0-9A-Z()-]` raises `CellarError` before a query is sent). `acts(celexes)` describes the given acts in one query (`VALUES`), in the given order, as `CellarAct`s (CELEX, work ELI, Czech title, the earliest of the entry-into-force days not before the date of the document (`work_date_document`; Cellar gives DSA a day before it, and an act with no other day raises `CellarError`), end of validity with `9999-12-31` as `None`); an act Cellar does not know or one without an ELI, a Czech title or an entry-into-force day raises `CellarError`. `consolidated_versions(celex)` returns the consolidated versions from the oldest as `ConsolidatedVersion`s (version CELEX, the day it starts and everything it consolidates as `ConsolidatedResource`s: the act itself, its corrigenda, the amendments it took in and sometimes the previous version); only resources with a CELEX count as versions. Tests replay the recordings `tests/fixtures/sparql/cellar_*.json` through `FakeSparqlClient`.

### eurlex_versions.py
Pure functions over what Cellar gives. `act_versions(act, consolidated, retrieved_on)` returns the act's `ActVersion`s: the text of the Official Journal (`…/oj`, promulgated, in force from the earliest entry-into-force day to the end of validity, IRI the work ELI) and the consolidated versions, each ending the day before the next starts and the last at the end of validity, with the Cellar document (`celex_resource`) as IRI. `versions_in_scope(versions, day)` picks, as `esbirka_scope` does, the version in force on the day (a consolidated one; the OJ text only for an act without them) and every later consolidated version. `version_catalog(versions)` is the `VersionCatalog` of source `eurlex`. `consolidates_amendment(act, version)` says whether a consolidated version consolidates another act (not only the act itself and its corrigenda). `amendments_of(act, consolidated)` returns `FoundAmendments`: an `Amendment` for every other act with a work ELI (`is_work_eli`) a version consolidates, effective from the first version that lists it (the lists are not cumulative), the amending CELEX numbers, and the CELEX of the skipped corrigenda and earlier versions. `act_catalog(acts, amendments)` is the `ActCatalog` of source `eurlex` with each act once.

### eurlex_download.py
`FormexDownloader(opener, cache, max_package_bytes)` downloads the Formex 4 package of a Cellar document by CELEX (`package(celex)`: `GET FORMEX_BASE_URL<CELEX>` with `Accept: application/zip;mtype=fmx4` and `Accept-Language: ces`, followed through the 303 to the zip) into `<cache>/<CELEX>.zip` and returns its path; a package already in the cache is not downloaded again, because a document with a given CELEX does not change. The CELEX is checked with `eurlex_model.require_celex` first (it becomes a file name). A 404 (no Czech Formex, unknown document) and a 406 (no Czech language version) are `FormexUnavailableError`; another status, an unreachable server, an incomplete package and one over `MAX_PACKAGE_BYTES` are `DownloadError`. The pause between requests is a `PacedOpener` around the opener. Tests use `FakeCellar` (`cellar` fixture in `tests/conftest.py`), which records the requests with their headers and answers 404 for an unpublished document and 406 for one published without Czech (`publish_without_czech`).

### formex_markup.py, eurlex_formex.py
`eurlex_formex.read_package(path)` reads a Formex package in memory and returns the roots of its documents in the order of `REF.PHYS` in the descriptor (`….doc.xml` or `….doc.fmx.xml`), not of the zip; a damaged zip, a package without exactly one descriptor, a missing file and invalid XML are `FormexError`. `parse_text(documents)` returns a `FormexText`: `units` (articles from `ENACTING.TERMS` and its `DIVISION`s, then annexes: `ANNEX` documents of an OJ text, `CONS.ANNEX` of a consolidated version) and `recitals` (`CONSID` of the preamble; empty in a consolidated version). A `FormexUnit` has its `UnitKind`, number (`5a` from `TI.ART`, `II` from `PŘÍLOHA II`, an unnumbered annex by its order, `12` from `(12)`), heading (`STI.ART`; for an annex `STI` or the title lines after the first), content and `divisions` (`Division` with the path `/div_2/div_1` by position, because Formex gives divisions no identifier). Another document root, an article without a number and a recital without one are `FormexError`. `formex_markup.unit_nodes(elements, FootnoteIndex(document))` turns the elements of a unit into `FormexNode`s (position, depth, text, footnotes, header lines; `with_text`, so `unit_splitting` splits them like e-Sbírka fragments): every block (`ALINEA`, `P`, `TXT`…) is a line, other elements stay inline (an unknown element joins the line rather than splitting it), `NO.PARAG`/`NO.P` starts the next line, an item of a `DASH` list starts with `—`, and `PARAG`, `ITEM`, `GR.SEQ` and `QUOT.S` make their lines one level deeper. Quotation marks come from `QUOT.START`/`QUOT.END` codes. A footnote (`NOTE`, or `NOTE.REF` to a note of a table's `GR.NOTES`) is ` 1)` in the text (the number of `NOTE.ID`, or `NUMBER.ORG` such as `*`) and a `Footnote` (mark, text) of the line; a reference to a note the file lacks is a `FormexError`. A table (`TBL`) is one node with a `cell | cell` line per row and its leading `HEADER` rows as `header_lines`. Processing instructions (`<?CLG.MDFO?>`) never reach the tree. The excerpts in `tests/fixtures/formex/` come from the eIDAS packages (OJ text and the consolidated version of 2024-10-18).

### chunker_eurlex.py
`build_chunks(version, units, max_chars)` makes the chunks of one EU version from `FormexUnit`s in the given order; the composition root passes the recitals of the Official Journal text before the articles and annexes of the version, because a consolidated version carries no recitals. The chunk id is the version id plus the subdivision as EUR-Lex names it (`…/2024-10-18/art_5a`, `…/anx_II`, `…/rct_12`), the label `Čl. 5a`, `Příloha II` or `bod 12 odůvodnění`, the breadcrumb comes from the unit's divisions, `footnotes` are `1) text` (`*) text` for a note of a quoted act), each once, and `eli` is the ELI of the version the text was published in: `version_eli` of the version, of the Official Journal text for a recital. Nothing of the version enters the embed text, so a recital has the same `content_hash` in every version and the indexer embeds it once. Long units are split by `unit_splitting.chunk_parts`; two units with one id raise `DuplicateChunkIdError`. `chunk_file_name(version)` is `reg_2014_910_2024-10-18.json` (`…_oj.json` for the Official Journal text), matched by `CHUNK_FILE_NAME`; the e-Sbírka pattern matches these names too, so the EU chunk files need a directory of their own.

### eurlex_load.py
The composition root of the EU acts. `read_metadata(source, celexes, LoadDays(scope, retrieved_on))` asks an `ActSource` (`CellarCatalog`) for all listed acts at once and for each one's consolidated versions, and describes the acts their versions consolidate that are not listed themselves; any `CellarError` stops it before anything is downloaded, because a version catalog missing an act would withdraw its versions. The `Metadata` holds a `ListedAct` per act (the `Act`, all its versions, the `ScopedVersion`s in scope with the CELEX of the document holding their text, the `FoundAmendments`) and the amending acts, and gives the `version_catalog` (every version, also out of scope) and the `act_catalog` (listed and amending acts with the amendments). `chunk_versions(metadata, packages, ChunkSettings(output, max_chars))` reads the Formex packages through a `PackageSource` (`FormexDownloader`): the Official Journal text of every act for its recitals, and the text of each version in scope; it writes a chunk file per version with `chunker_eurlex`, each package of an act read once. A consolidated version Cellar does not have in Czech (404, 406) that consolidates no amendment (`ScopedVersion.consolidates_amendment` is false: only the act itself and its corrigenda) is replaced by the Official Journal text (`ListedAct.official_journal`, written once), a `ReplacedVersion`; any other version whose package Cellar does not have in Czech, cannot be parsed, has no article or annex, or has two units with one id is a `SkippedVersion` with the reason; an act without a Czech Official Journal text is a `MissingRecitals` and its versions have no recitals. Chunk files of other versions are deleted from the output. `main()` (`--acts`, default `eurlex_acts.toml`; `--work`, default `esbirka/eurlex`, laid out by `EurlexWork`: `formex/`, `chunks/`, `catalog.json`, `acts.json`; `--date`; `--max-chars`) takes an injected `SparqlClient`, `Opener` and the current day; in production the opener is `urllib.request.urlopen` with `REQUEST_PAUSE_SECONDS` between requests. An invalid list, a `CellarError` or an unreachable Cellar stops it with status 1 before anything is written, a `DownloadError` before the catalogs are written.

### tools/compare_chunks.py
Pairs two chunk JSON files of the same act by paragraph number (joining the parts of a split paragraph) and reports differences in text, heading and breadcrumb after whitespace normalization. Reads the bare list and formats 2 and 3. Used to validate a new pipeline against an existing one.

### tools/evaluate_embedding.py, tools/evaluation*.py, evaluation/
Model selection is done by recorded measurement (see `evaluation/README.md`). `evaluation/corpus/v1/` is a frozen corpus (eleven acts, chunk files plus `corpus.toml` with `version`, `max_chars` and skipped units), `evaluation/queries/v1.toml` a query set with known relevant units written as `ACT:UNIT:NUMBER` and one of eight categories (`QueryCategory`). Neither is edited once a measurement is stored; a change is a new version. Measurements are stored in `evaluation/results/` since 1 December 2026, so v1 of both is closed. `evaluation/corpus/v2/` to `v4/` hold the same acts, versions and units as v1 split with `--max-chars` 4000, 2000 and 1000; they were measured to decide the limit (it stays 8000) and are closed as well, and models are still compared over v1. `tests/test_evaluation_data.py` checks for every corpus that it holds every relevant unit, fails when the hash of the query set or of a corpus file differs from the one in a stored record, and fails when a record names a corpus the repository does not hold.

The modules have one responsibility each: `evaluation_corpus` reads the corpus into `Document`s (`CorpusError`), `evaluation_queries` reads the query set (`QuerySetError`), `evaluation_metrics` holds the pure metrics (nDCG@10 as the headline, Recall@1/5/10/20, MRR@10; relevance is binary), `evaluation_ranking.UnitRanker` ranks units by exact cosine similarity in numpy and collapses the parts of a unit to its most similar part, `evaluation.evaluate(embedder, benchmark, clock)` embeds the corpus and the queries and scores each query (`EXACT_COSINE` of `UnitRanker`); `evaluation.evaluate_index(model, benchmark, search, database, clock)` indexes the corpus files (`Corpus.paths`, without `Corpus.skipped`) with `indexer.index` and ranks units with `IndexedUnitRanker` over the server's method from `SEARCH_METHODS`, in versions in force on `Corpus.retrieved_on`. The `Evaluation` names its `SearchMethod` (strategy, similarity, exact, analyzer, ANN index), which the record carries as `search` (a relevant unit missing in the corpus raises `UnknownUnitError` before anything is embedded), and `evaluation_record.write_record` writes `<results>/<model>/<time>__<backend>__<revision>.json` only as a new file (`RecordExistsError`). `evaluate_embedding.main()` is the composition root; it takes the license and the hardware as arguments because nothing can measure them, and `--search` (`exact`, the default, or a method of the server, measured over a temporary database). In tests the model is `TopicEncoder` (a vector counting topic words, so the ranking is predictable) and the corpus comes from `write_corpus` and `corpus_chunk` in `tests/conftest.py`.

### embedding.py, embedding_ollama.py, embedding_sentence_transformers.py, embedding_onnx.py, embedding_backends.py
Embedding is behind abstractions; neither the indexer nor the server knows a runtime. `embedding.py` holds the protocols and the shared policy: `TextEncoder.encode(texts) -> Encoding` (vectors plus the positions of the texts the model truncated to its context) is a model runtime, `PrefixingEmbedder(encoder, query_prefix=, document_prefix=)` implements `DocumentEmbedder.embed_documents` (for the indexer) and `QueryEmbedder.embed_query` (for the server), and `EmbeddingProfile` (backend, model, revision, dimensions, context tokens, both prefixes) says what made the vectors. `EmbeddingModel` pairs a profile with its embedder; runtime failures are `EmbeddingBackendError`.

`embedding_ollama.py` is the runtime behind a server: `OllamaEncoder(client, model)` over an injected `ollama.Client`. It embeds a batch with truncation forbidden and, when Ollama answers that the input exceeds the context, goes text by text to find exactly which ones to truncate. `describe()` returns the name Ollama lists the model under (`nomic-embed-text:latest`), its digest as the revision and the model's own context (`show()`). Every embed request passes that context as `num_ctx`, because without it Ollama runs the model with its default (4096) and silently cuts `qwen3-embedding` short. For `bge-m3` the context is only an upper bound: Ollama 0.33.2 refuses its texts over 2048 tokens whatever context it reports (see `docs/esbirka-integration.md`); the truncated texts themselves are always found exactly.

`embedding_sentence_transformers.py` is the runtime in the process: `SentenceTransformersEncoder(model, name=, revision=)` over an injected model (the `SentenceModel` protocol). It calls the model with an empty prompt, which switches off the model's own default prompt, so only the profile's prefixes decide what the model is given, and it finds the truncated texts by tokenizing them without truncation. `load(name, device=, revision=)` imports the library only then (`EmbeddingBackendError` with the install command when it is missing), refuses a model given as a directory path (its revision is unknown), resolves the revision (newest when none is given) to a commit with `huggingface_hub.resolve_revision` in the cache sentence-transformers uses (`SENTENCE_TRANSFORMERS_HOME`), and loads exactly that commit. Hub, device and CUDA failures become `EmbeddingBackendError`. `library_version()` names sentence-transformers and torch. A failure of the model while embedding (torch raises `RuntimeError` also for out of memory) becomes an `EmbeddingBackendError` too.

`embedding_onnx.py` is the runtime in the process without torch: `OnnxEncoder(OnnxModel(session, tokenizer, pad_id), facts)` over an injected ONNX Runtime session and a `tokenizers` tokenizer. The tokenizer truncates to the model's context and reports what it cut off (`overflowing`), the encoder pads each batch itself and asks the graph for its `sentence_embedding` output, so pooling stays in the exported model. The encoder expects the tokenizer already set up that way (`load` does it); its constructor does not touch it. A failure of the graph while embedding becomes an `EmbeddingBackendError`. `load(name, device=, revision=)` takes `onnx/*` and `sentence_bert_config.json` of the model's Hugging Face repository in the given revision (`snapshot_download`; newest when none is given), reads the context from `sentence_bert_config.json`, the padding token from `onnx/special_tokens_map.json` and the revision from the name of the snapshot directory. It runs on the CPU only and refuses another device, a model given as a directory path, a repository without the required files, a configuration without `max_seq_length` or `pad_token`, a graph without `sentence_embedding` and a graph whose inputs are not exactly `input_ids` and `attention_mask`; a name the hub cannot read, a graph ONNX Runtime cannot read and an unreadable tokenizer file become an `EmbeddingBackendError`. ONNX Runtime and tokenizers offer no narrower ancestor than `Exception`, so it is caught around each single library call.

Both in-process encoders embed through `embedding_batching.embed_in_batches(token_counts, embed_batch, limits)`, which returns the vectors in the order of the input. It splits the texts with `plan_batches(token_counts, limits)`: longest first, at most `max_texts` in a batch and at most `attention_budget` cells of the attention matrix (texts × longest²), because attention memory grows with the square of the length. `embedding_libraries.OptionalLibraries(backend, install_command).load(name)` imports an optional library only when a backend is used and says how to install it when it is missing. `embedding_hub.refuse_directory(name)` is the check both share for a model given as a directory, which has no revision.

`embedding_backends.py` is the only place that knows which backends exist (`BACKENDS`, name → factory); `BackendSettings` carries where they run (`ollama_host`, `device`). `connect(ModelChoice(backend, model, revision), settings, prefixes)` returns an `EmbeddingModel` with the profile resolved from the runtime (the dimension by embedding a probe text) and the given `Prefixes` (none by default; only the evaluation tool passes them so far); `runtime_version(backend, settings)` returns the version of the runtime behind a backend, which a measurement record needs and a profile does not carry; `reopen(profile, settings)` returns the embedder of a stored profile: it asks the backend for the profile's revision (the in-process backends load that commit; Ollama can only offer what it has) and refuses a model whose revision differs. A new runtime is a new `TextEncoder` with `describe()` and one entry in `BACKENDS`, never a branch in the indexer or the server.

### czech_stemmer.py, fulltext_analysis.py
LanceDB's tokenizers do not inflect Czech, so text is analyzed in Python: `fulltext_analysis.search_terms(text)` splits the casefolded text into words (letters and digits), stems each with `czech_stemmer.stem` (the light stemmer of Dolamic and Savoy, as in Lucene; it knows the case endings with and without diacritics, so a query typed without them gets the same stem) and folds the stem. `ANALYZER` (`cs-light-1`) names the analysis; the manifest stores it, and another analysis is a new name and a rebuilt database.

### indexer.py
Reads format 2 and 3 chunk files, lets the connected model compute embeddings in batches (`BATCH_SIZE=32`), and stores the chunks in a LanceDB table named `law_chunks` (besides the text and the vector every row carries `act_id`, `version_id`, `act_citation`, `unit`, `label`, `part`/`part_count`, `ordinal`, `group_heading`, `footnotes`, `eli`, `valid_from`/`valid_to`, `content_hash` and `search_text`, the analyzed terms of the embed text). The table carries no LanceDB embedding function; the vector dimension comes from the model's profile. The row builder emits every column, because `table.add` silently drops a column missing in the first row of a batch. The ids of chunks the model truncated to its context are printed.

`index(chunk_paths, db_path, model, ...)` takes an `EmbeddingModel`; `main(arguments)` is the composition root that connects it (`--backend`, `--model`, `--revision`, `--ollama-host`, `--device`; by default `BAAI/bge-m3` over sentence-transformers, and a model listed in `default_model.MEASURED_REVISIONS` in the revision it was measured in unless `--revision` says otherwise) and reports `EmbeddingBackendError` (Ollama unreachable, unknown model) with exit status 1. `index()` loads all files before it deletes anything. On a new database or `--recreate` it drops the table, resets `metadata.sqlite` with the manifest and creates the table, so an existing table always has a manifest. Appending to a database without a manifest, with a manifest of another schema version, or with another embedding profile raises `IncompatibleDatabaseError`. Acts and versions are registered (and their records replaced) before the chunk rows, each version with its outline (`outline.outline_of(chunks)`: the divisions of the first parts of its units with their unit ranges). `--aliases` (default `aliases.toml`, read by `act_aliases.read_aliases`, `AliasError` exits with status 1) replaces the abbreviations stored in the database. `--acts` (an `act_catalog` file from `esbirka_load.py acts`, once per source; `ActCatalogFileError` exits with status 1) replaces the stored catalog of its source; catalogs of other sources stay, and without it the stored catalog stays. Updating: for each version of the input the indexer compares the rows in the table with the chunks of its file by `chunk_table.RowFingerprint` (`id`, `content_hash` and every short column: `ordinal`, act, unit, label, part, `eli`, `source`, `char_count`, validity; the text columns are covered by the hash) and rewrites a version that differs as a whole (`ChunkTable.replace_version`), so orphaned chunks go and a changed validity reaches every row; an identical version is left alone. `_VersionWriter` takes the stored vector of any text whose `content_hash` the table already has (another version, or a version written earlier in the same run) and embeds the rest once per text. Versions missing in the input stay as history; `catalogs=` (`--catalog`, once per source, each a `VersionCatalog`) gives them the validity of the catalog of their source and removes the versions it does not list (`allowed_withdrawals` applies to each catalog); two catalogs of one source, version or act catalogs alike, raise `DuplicateCatalogError` before anything is read or written; the catalogs are reviewed (`_review_catalogs`) before anything is written and applied (`_apply_review`) after the versions are. `index()` returns an `IndexSummary` (new, changed, unchanged, revalidated and withdrawn versions, embedded and reused vectors, ids of truncated chunks) and prints it; after a run that changed anything it compacts the table (many small writes slow queries down by an order of magnitude) and rebuilds the full-text index and the ANN index (a failure of the ANN index is only a warning; the server then searches exactly). Then it removes the table versions superseded more than `version_grace` ago (`VERSION_GRACE`, 30 s): every write is a new LanceDB version with its own manifest (after the initial load of the Sbírka 14,764 versions and 6.5 GB of 9.4 GB), and the version a server query that started before the last write is still reading must stay. Skips § 3080 of the civil code by default (a list of repealed laws); `--skip` takes `ACT:UNIT:NUMBER` entries.

### chunk_table.py, version_catalog.py
`ChunkTable` wraps the LanceDB table for the indexer and the server: `fingerprints()` (`RowFingerprint`s of all rows by version), `vectors(content_hashes)` (stored vectors, looked up in batches of `LOOKUP_BATCH_SIZE`), `replace_version`, `set_validity`, `remove_version`, `compact()` (merges the files of small writes and removes no version: LanceDB's compaction would otherwise remove versions older than 7 days, even one a write has just superseded), `remove_versions_superseded_before(moment)` (keeps the latest version and the one that was the latest at `moment`; LanceDB takes only an age measured by its own clock when it starts, so `CLOCK_MARGIN` keeps a second more), `build_fulltext_index()` (over `search_text`, split only at spaces), `build_vector_index()` (`VECTOR_INDEX_TYPE` `IVF_SQ`, cosine; `IVF_PQ` distorted the candidates of bge-m3), `vector_index_type()` and, for the server, `unit_rows(version_id, unit, number)` (every part of a unit in document order, `DISPLAY_COLUMNS`) and `version_parts(version_id)` (label, part and content hash of every chunk of a version); the indexer's policy code depends only on the protocols `VersionRowWriter` (`vectors`, `replace_version`) and `VersionRowHistory` (`set_validity`, `remove_version`). Filters quote values with `sql_string`, so an apostrophe does not break them. `VersionCatalog` (source system, `version_id` → `Validity`) lists every version a source publishes; `review(known)` returns a `CatalogReview` with the known versions whose validity the catalog gives differently (`revalidated`, with the catalog's validity) and those it no longer lists (`withdrawn`); it refuses an implausible catalog with `ImplausibleCatalogError`: one that lists no version, or one by which more than `WITHDRAWAL_ALLOWANCE` (or `allowed_withdrawals`, `--allow-withdrawals`) known versions and more than `MAX_WITHDRAWN_SHARE` of them would be withdrawn. `write_catalog`/`read_catalog` store it as JSON (`{"format_version": 1, "source_system": …, "versions": […]}`); a file of another shape raises `CatalogFileError`.

### act_aliases.py, aliases.toml, czech_text.py, act_lookup.py, unit_label.py
`aliases.toml` maps an `act_id` to its abbreviations and customary names (`"cz/sb/2012/89" = ["OZ", "NOZ", "občanský zákoník"]`); `read_aliases(path)` validates it (`AliasError` for invalid TOML, an entry that is not a list of non-blank strings, or an alias shared by two acts regardless of case and diacritics). `czech_text.fold` removes case and diacritics; `contains_words(text, query)` says whether every word of the query is in the text, tolerating Czech endings (a common stem of at least `MIN_STEM` letters, endings of at most `MAX_ENDING`). `fold` removes the combining marks with a `str.translate` table, because it folds the titles of the whole catalog on every search by words. `ActFinder(acts, aliases)` finds acts: `named(reference)` gives every act named exactly by citation, identifier or alias, `find(query)` by citation (`89/2012 Sb.`, `89/2012`, `1/2000 Sb. m. s.`, `n1/1945 Ú. l. I`, `zákon č. 89/2012 Sb.`, `(EU) 2024/1183`, `nařízení (EU) č. 910/2014`, `směrnice 2002/58/ES`), identifier, alias and then words of the title or aliases (shorter titles first); `resolve(reference)` returns the single act named exactly by citation, identifier or alias and raises `UnknownActError` (with the acts the words would find as `suggestions`) or `AmbiguousActError` (`candidates`), never picking an act by approximate words. A citation is matched by one rule for every source, with no branch by jurisdiction: `parse_citation` reads the query and the citation stored with the act alike into a `Citation` (the two numbers in the order the source writes them and a mark without spaces and dots: `sb`, `sbms`, `uli`, `eu`, `es`; leading words such as `zákon č.` or `nařízení` are skipped) and caches the result (`_CITATION_CACHE_SIZE`, the whole catalog with room to spare), because the citations of the whole act catalog are read; a query without a mark names the act in every series. `parse_unit_label` turns `§ 2079`, `2079`, `čl. 5`, `čl. IV`, `příloha č. 2`, `příloha I` (Roman annex numbers only from I, V, X and L, so `příloha c.` stays the abbreviation of `č.`), a bare `příloha` (an unnumbered attachment is numbered by its order, so it is `1`), `bod 12 odůvodnění`, `odůvodnění 12` or `preambule` into a `UnitSelector` (unit kind and number as the chunk stores it, Roman numbers upper case) and raises `UnitLabelError` otherwise.

### version_changes.py, law_search.py, law_library.py, law_presentation.py
`compare_units(old_parts, new_parts)` returns `UnitChanges` (labels of changed, added and removed units, compared by the content hashes of all their parts). `law_search` holds the search abstraction: `SearchMethod.search(query, SearchScope(day, act_id, superseded), limit) -> list[Hit]` (a row and its similarity, `None` when the method has none); `VectorSearch(table, embedder_provider)` searches by cosine similarity with `scope_filter(scope)` (versions in force on the day, optionally one act, without the `superseded` versions; values quoted with `sql_string`) as a prefilter and recomputes `REFINE_FACTOR` times more ANN candidates with full vectors; `FulltextSearch(table)` analyzes the query with `search_terms` and ranks by BM25; `HybridSearch(vector, fulltext, candidates)` fuses their rankings with `reciprocal_rank_fusion` (RRF, k = 60). `SEARCH_METHODS` (`vector`, `fulltext`, `hybrid`; name → factory over `SearchResources(table, embedder, analyzer)`) is the only place that knows the methods; the full-text ones raise `IncompatibleIndexError` for an index of another analyzer. `DEFAULT_SEARCH_METHOD` is `vector`, the best on the query set v1. `LawLibrary(catalog, chunks, search)` is the read side the server asks: `find_acts`, `provision`, `structure` (optionally narrowed to divisions whose title contains given words, with their ancestors), `search`, `act_changes`, `new_versions` and `overview`; it depends on the protocols `LibraryCatalog` (the readers of `SqliteMetadataStore`) and `LibraryChunks` (`unit_rows`, `version_parts`), returns domain objects (`FoundActs`, `ActOnDay`, `Provision`, `Structure`, `SearchResult`, `ActChanges`, `Overview`) and raises `NoEffectiveVersionError` (with the versions the database has) when an act has no version in force on the day. The catalog of all acts answers for acts the database lacks: `find_acts` returns the acts of the database (also those only the catalog finds by title, because a SPARQL chunk file has none) apart from the catalog acts outside it, a reference that names exactly one catalog act outside the database raises `ActOutsideDatabaseError` (with the acts it amends) instead of `UnknownActError`, and `ActChanges.amendments` gives for each new version the amendments that took effect the day it started. `search` passes as `superseded` the versions in force on the day that `effective_version` does not pick (a promulgated text has no end of validity, so it stays in force beside the consolidated version that supersedes it), so search and `get_provision` read the same version. `law_presentation` turns them into the Markdown the tools return (Czech dates, one line per act, the label and citation of every unit, all parts and deduplicated footnotes of a provision, the data date of each source) and formats the errors a reader can fix (`format_unknown_act`, `format_ambiguous_act`, `format_act_outside_database`, `format_missing_version`); `find_act` lists at most `MAX_LISTED_OUTSIDE_ACTS` acts outside the database. Sources are never named in code paths: `SOURCE_NAMES_GENITIVE` and `SOURCE_NOTICES` are tables by `source_system`; a provision and a structure of an act whose source has a notice end with it (EUR-Lex: source, © European Union, CC BY 4.0, converted from Formex, only the Official Journal is authentic), and search results end with the notice of each source among their hits once (`SearchResult.source_systems`, from the acts of the hits).

### mcp_law_server.py
The MCP boundary and composition root. `open_library(db_path, settings, search_method)` opens `metadata.sqlite`, the table and the search method on the first tool call (`_get_library`; a failed opening is retried on the next call) and refuses with `UnavailableDatabaseError` a missing database, a database without a manifest or with a manifest of another schema (advising `indexer.py --recreate`), a missing table and an unknown search method. The query embedder is built from the manifest (`embedding_backends.reopen`) only on the first search, so a query is always embedded by the model, revision and prefix the database was built with, and tools that do not search work without the model; an in-process model runs on the device from `LAW_DEVICE`. Each tool parses its arguments (a day as `YYYY-MM-DD`, empty for `today()`, which tests replace; `top_k` clamped to 1–`MAX_RESULTS`), asks `LawLibrary` and formats the answer; `_answer` translates the errors a reader can fix (`UnavailableDatabaseError` as `Chyba inicializace: …`, `InvalidRequestError`, `UnitLabelError`, `UnknownActError`, `AmbiguousActError`, `ActOutsideDatabaseError`, `NoEffectiveVersionError`, `EmbeddingBackendError` as `Chyba vyhledávání: …`) into a message. `main()` takes `--transport` (`stdio`, `sse`, `streamable-http`), `--port`, `--host`, `--allowed-host` and `--search` (choices from `SEARCH_METHODS`). The protection against DNS rebinding FastMCP turns on for the local host it was built with stays on for any `--host`; `--allowed-host` adds Host headers (and `http://` origins) to the local ones. The table is opened with `READ_CONSISTENCY_INTERVAL` 0, so a long running server sees the rows an update in another process wrote (otherwise it would keep the version it opened, whose files the indexer removes after its run). The analyzer from the manifest goes into `SearchResources`; an `IncompatibleIndexError` becomes an `UnavailableDatabaseError` with advice to rebuild.

### default_model.py, fetch_model.py
`default_model` holds `DEFAULT_BACKEND` (sentence-transformers), `DEFAULT_MODEL` (`BAAI/bge-m3`), `MEASURED_REVISIONS` and `model_choice(backend, model, revision)`, the `ModelChoice` in the given revision, else the measured one, else the newest; the indexer and `fetch_model` connect the model through it. `fetch_model.py` connects the default model on the CPU, so the build of the image stores in `SENTENCE_TRANSFORMERS_HOME` exactly the commit the server's `reopen` loads offline (`HF_HUB_OFFLINE=1` in the image).

### http_download.py, esbirka_download.py, law_update.py
`http_download` knows no source: `Opener` opens a request like `urllib.request.urlopen` (`HttpResponse` is what it returns; `FakeHttpResponse` in tests), and `save_response(response, target, max_bytes=None)` writes the body into `<name>.part`, checks it against `Content-Length` and moves it over `target` only when complete, with the server's `Last-Modified` as its time; an incomplete body and a body over `max_bytes` (checked while reading, for servers that send no length) are a `DownloadError`, a write error is left to the caller. `PacedOpener(opener, pause_seconds, sleep)` wraps an `Opener` and waits between requests (not before the first). `download_dumps(directory, names, opener)` downloads dumps from `DUMP_BASE_URL` through an injected `Opener` (`urllib.request.urlopen` in production, `FakeDumpServer` in tests) and saves each with `save_response`; a stored dump is asked for with `If-Modified-Since` and a 304 keeps it (`DownloadSummary`: downloaded, unchanged). Every failure (HTTP status, unreachable server, incomplete transfer) is a `DownloadError` naming the dump. `law_update.py` is the composition root of the whole update: it downloads `DUMPS` into `<work>/dumps` (`--no-download` skips it; Cellar is still asked), runs `esbirka_load.main` for `import`, `chunk` and `acts`, `eurlex_load.main` into `<work>/eurlex` (`--eurlex-acts`, default `eurlex_acts.toml`; `--no-eurlex` skips it and passes the indexer no EU catalog, so the EU versions in the database stay as they are) and one `indexer.main` over the chunk files of both sources with the version catalog and the act catalog of each (`IndexedSource`: `WorkDirectory` and `EurlexWork`; `--db`, default `LAW_DB_PATH`; `--device`, `--allow-withdrawals` passed on), so the initial load and the monthly update are one command and each step reports and fails as on its own command line. `Connections` holds what it reads from (the dumps' `Opener`, the Cellar `SparqlClient` and the Formex `Opener`; tests replace them). It stops with status 1 on a `DownloadError`, on any failure of `eurlex_load` (before the indexer runs) and when no e-Sbírka version has a chunk file.

### Dockerfile, compose.yaml
One Dockerfile, two variants (`TORCH_VARIANT`, extra `cpu` or `cuda`). Stage `build` syncs the locked dependencies with the extra `sentence-transformers` into `/app/.venv` and copies `src/`, `aliases.toml`, `eurlex_acts.toml` and `corrections/` (`.dockerignore` lets only these in); stage `model` runs `fetch_model.py` into `/opt/models`; stage `runtime` (Python 3.14 slim, user `law`, volume `/data`, `LAW_DB_PATH=/data/law_db`, `HF_HUB_OFFLINE=1`) starts the server over streamable HTTP on `0.0.0.0:8765`. `compose.yaml` has the service `law` (port bound to `127.0.0.1`), `update` (profile `update`) and `index-gpu` (profile `gpu`, image `legal-mcp:cuda`, reserves the GPU).

### law_db/
Database directory (not in git). Contains the LanceDB table `law_chunks` with vectors, full-text terms, chunk metadata, a full-text and an ANN index, and `metadata.sqlite` with the manifest, acts, versions, outlines and aliases. A database built in an older schema must be rebuilt with `--recreate`.

### docs/legal/html/
Source HTML files downloaded from EUR-Lex. Currently: `eidas_910_2014.html` (nařízení eIDAS) and `eidas_2024_1183.html` (nařízení 2024/1183, which amends it). Download URL format: `https://eur-lex.europa.eu/legal-content/CS/TXT/HTML/?uri=CELEX:{ID}`.

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LAW_DB_PATH` | `./law_db` | Path to LanceDB directory |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama API URL (for a database built with `--backend ollama`) |
| `LAW_SEARCH` | `vector` | Search method of the server (`vector`, `fulltext`, `hybrid`); `--search` overrides it |
| `LAW_DEVICE` | chosen by the library | Device of an in-process model (`cpu`, `cuda`) |
| `LAW_DATA` | `./data` | Host directory `compose.yaml` mounts at `/data` (database and the update's work directory) |
| `SENTENCE_TRANSFORMERS_HOME`, `HF_HUB_OFFLINE` | set in the image | Where the model lies in the image and that it is read without network |
