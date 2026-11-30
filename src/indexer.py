"""
Indexer zákonných chunků do LanceDB.

Načte soubory chunků z chunker_esbirka.py (formát s popisem aktu a znění,
viz chunk_file.py), vygeneruje embeddingy přes Ollama a uloží je do LanceDB.
Soubory ve starém formátu (holý seznam chunků z chunker.py a chunker_html.py)
odmítne.

Vedle tabulky chunků vede v adresáři databáze soubor metadata.sqlite
(metadata_store.py) s manifestem, akty a zněními. Manifest říká, v jakém
schématu a jakým modelem databáze vznikla; do databáze bez manifestu nebo
s jiným manifestem indexer nepřidává a chce --recreate.

Použití:
    # Základní (nomic-embed-text přes lokální Ollama)
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db

    # Víc souborů najednou
    python indexer.py esbirka_sb_2012_89_chunks.json esbirka_sb_2012_90_chunks.json --db ./law_db

    # Jiný model nebo host
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db \
        --model mxbai-embed-large --ollama-host http://localhost:11434

    # Vyčisti DB a zaindexuj znovu
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db --recreate

    # Test bez skutečného embeddingu (ověř parsing)
    python indexer.py esbirka_sb_2012_89_chunks.json --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import lancedb
from lancedb.embeddings import OllamaEmbeddings
from lancedb.pydantic import LanceModel, Vector

from chunk_file import ChunkFile, ChunkFileError, read_chunk_file
from law_model import Manifest, UnitKind, UnitRef
from metadata_store import ManifestStore, MissingManifestError, SqliteMetadataStore, VersionRegistry

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

TABLE_NAME = "law_chunks"
METADATA_FILE_NAME = "metadata.sqlite"

# Verze schématu tabulky chunků a metadat. Verze 1 je tabulka bez manifestu
# a bez sloupců aktu a znění.
SCHEMA_VERSION = 2

# Výchozí embedding model — nomic-embed-text je dobrý pro vícejazyčný text
# a běží rychle na RTX 4070. Alternativa: mxbai-embed-large (lepší kvalita,
# 2× pomalejší), nebo bge-m3 (nejlepší pro češtinu, 3× pomalejší).
DEFAULT_MODEL = "nomic-embed-text"
DEFAULT_HOST = "http://localhost:11434"

# § 3080 občanského zákoníku je seznam zrušených předpisů, ne věcný obsah.
DEFAULT_SKIPPED_UNITS = (UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "3080"),)

# Batch size pro volání Ollama — příliš velký batch zahltí RAM
BATCH_SIZE = 32

# Maximální délka embed textu v znacích.
# nomic-embed-text má kontext 8192 tokenů; česká právní terminologie tokenizuje
# přibližně na 1.5–2 znaky/token → bezpečná hranice ~8 000 znaků.
# Při překročení je text zkrácen s upozorněním (celý text paragrafu zůstává v DB).
MAX_EMBED_CHARS = 8_000

# Počet řádků v jednom zápisu do LanceDB
STORE_BATCH_SIZE = 500


class IncompatibleDatabaseError(RuntimeError):
    """Databáze vznikla v jiném schématu nebo jiným modelem, než jakým se teď indexuje."""


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def make_schema(embedding_func: OllamaEmbeddings) -> type[LanceModel]:
    """Vytvoří LanceModel schema s dimenzí odpovídající zvolenému modelu."""

    ndims = embedding_func.ndims()

    class LawChunk(LanceModel):
        # Vektorové pole — automaticky indexováno
        vector: Vector(ndims) = embedding_func.VectorField()  # type: ignore[valid-type]

        # Text pro embedding (breadcrumb + heading + text paragrafu)
        embed_text: str = embedding_func.SourceField()

        # Identita: akt, znění a jednotka znění. `id` je znění + cesta uzlu (+ "#k" u části).
        id: str  # "cz/sb/2012/89/2026-01-01/dokument/norma/…/par_2079"
        act_id: str  # "cz/sb/2012/89"
        version_id: str  # "cz/sb/2012/89/2026-01-01"
        act_citation: str  # "89/2012 Sb."
        unit: str  # paragraf, clanek, preambule, priloha
        number: str  # "2079"
        label: str  # "§ 2079", "Čl. 5", "Příloha č. 2"
        part: int  # pořadí části rozdělené jednotky
        part_count: int
        ordinal: int  # pořadí chunku ve znění

        # Obsah pro zobrazení výsledků
        heading: str  # "Základní ustanovení" nebo ""
        group_heading: str  # skupinový nadpis nad jednotkou nebo ""
        breadcrumb: str  # "ČÁST ČTVRTÁ > HLAVA II > Koupě"
        text: str  # Čistý text jednotky
        footnotes: list[str]  # texty odkazovaných poznámek pod čarou

        # Původ a platnost
        eli: str
        valid_from: str  # ISO datum
        valid_to: str | None  # None = bez omezení
        content_hash: str  # otisk embed textu — mění se jen při změně obsahu
        source: str  # "e-Sbírka sb/2012/89/2026-01-01"
        char_count: int

    return LawChunk


# ---------------------------------------------------------------------------
# Embedding s retry a progress
# ---------------------------------------------------------------------------


def embed_batch(
    func: OllamaEmbeddings,
    texts: list[str],
    batch_size: int = BATCH_SIZE,
) -> list[list[float]]:
    """Generuje embeddingy po dávkách s progress výpisem."""
    all_vectors: list[list[float]] = []
    total = len(texts)

    for i in range(0, total, batch_size):
        batch = texts[i : i + batch_size]
        end = min(i + batch_size, total)

        t0 = time.time()
        try:
            vectors = func.compute_source_embeddings(batch)
        except Exception as e:
            print(f"\n  Chyba v batch {i}–{end}: {e}", file=sys.stderr)
            print("  Zkus: ollama pull nomic-embed-text", file=sys.stderr)
            raise

        elapsed = time.time() - t0
        speed = len(batch) / elapsed if elapsed > 0 else 0
        print(
            f"  [{end:4d}/{total}] {speed:.1f} chunků/s ({elapsed:.1f}s pro {len(batch)} chunků)",
            end="\r",
        )

        all_vectors.extend(vectors)

    print()  # newline po \r
    return all_vectors


# ---------------------------------------------------------------------------
# Hlavní indexovací logika
# ---------------------------------------------------------------------------


def load_chunks(paths: list[Path]) -> list[dict[str, Any]]:
    """Načte a sloučí chunky z více souborů chunků.

    Každý chunk nese údaje o aktu a znění ze svého souboru a pořadí ve znění.
    """
    return _merge_chunks(_read_chunk_files(paths))


def _read_chunk_files(paths: list[Path]) -> dict[Path, ChunkFile]:
    return {path: read_chunk_file(path) for path in paths}


def _merge_chunks(chunk_files: dict[Path, ChunkFile]) -> list[dict[str, Any]]:
    """Chunky všech souborů v daném pořadí; z chunků se stejným `id` zůstane první."""
    all_chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for path, chunk_file in chunk_files.items():
        chunks = _chunks_with_their_version(chunk_file)

        duplicates = 0
        for chunk in chunks:
            if chunk["id"] in seen_ids:
                duplicates += 1
                continue
            seen_ids.add(chunk["id"])
            all_chunks.append(chunk)

        print(
            f"  {path.name}: {len(chunks)} chunků"
            + (f" ({duplicates} duplikátů přeskočeno)" if duplicates else "")
        )

    return all_chunks


def _chunks_with_their_version(chunk_file: ChunkFile) -> list[dict[str, Any]]:
    """Platnost se bere ze znění souboru, ne z chunku: znění je jejím jediným zdrojem."""
    act, version = chunk_file.act, chunk_file.version
    return [
        chunk
        | {
            "act_id": act.act_id,
            "version_id": version.version_id,
            "act_citation": act.citation,
            "valid_from": version.valid_from,
            "valid_to": version.valid_to,
            "ordinal": ordinal,
        }
        for ordinal, chunk in enumerate(chunk_file.chunks, start=1)
    ]


def _row(chunk: dict[str, Any], vector: list[float]) -> dict[str, Any]:
    """Řádek tabulky se všemi sloupci schématu.

    LanceDB odvozuje sloupce dávky z jejího prvního řádku a sloupec, který
    v něm chybí, zahodí celé dávce. Proto se nic nevynechává.
    """
    return {
        "vector": vector,
        "embed_text": chunk.get("embed_text") or chunk["text"],
        "id": chunk["id"],
        "act_id": chunk["act_id"],
        "version_id": chunk["version_id"],
        "act_citation": chunk["act_citation"],
        "unit": chunk["unit"],
        "number": chunk["number"],
        "label": chunk["label"],
        "part": chunk.get("part", 1),
        "part_count": chunk.get("part_count", 1),
        "ordinal": chunk["ordinal"],
        "heading": chunk.get("heading") or "",
        "group_heading": chunk.get("group_heading") or "",
        "breadcrumb": chunk.get("breadcrumb") or chunk.get("context_heading") or "",
        "text": chunk["text"],
        "footnotes": chunk.get("footnotes") or [],
        "eli": chunk["eli"],
        "valid_from": chunk["valid_from"],
        "valid_to": chunk["valid_to"],
        "content_hash": chunk["content_hash"],
        "source": chunk["source"],
        "char_count": chunk["char_count"],
    }


def index(
    chunk_paths: list[Path],
    db_path: Path,
    model: str = DEFAULT_MODEL,
    ollama_host: str = DEFAULT_HOST,
    recreate: bool = False,
    batch_size: int = BATCH_SIZE,
    skip_units: set[UnitRef] | None = None,
) -> None:
    """
    Zaindexuje chunky do LanceDB.

    Args:
        chunk_paths: Seznam JSON souborů z chunkeru.
        db_path: Adresář pro LanceDB databázi.
        model: Název Ollama embedding modelu.
        ollama_host: URL Ollama API.
        recreate: Pokud True, smaže existující tabulku i metadata a vytvoří nové.
        batch_size: Počet chunků v jednom Ollama volání.
        skip_units: Jednotky, které se neindexují, ve všech zněních aktu a se všemi částmi
            (např. § 3080 občanského zákoníku, seznam zrušených zákonů).
    """
    print("\n1) Načítám chunky...")
    chunk_files = _read_chunk_files(chunk_paths)
    chunks = _without_skipped(_merge_chunks(chunk_files), skip_units)
    print(f"   Celkem ke zpracování: {len(chunks)} chunků")

    print(f"\n2) Připojuji Ollama ({ollama_host}, model={model})...")
    embed_func, ndims = _connect_model(model, ollama_host)

    print(f"\n3) Připojuji LanceDB ({db_path})...")
    db = lancedb.connect(str(db_path))
    store = SqliteMetadataStore(db_path / METADATA_FILE_NAME)
    manifest = Manifest(
        schema_version=SCHEMA_VERSION, embedding_model=model, embedding_dimensions=ndims
    )
    table_exists = TABLE_NAME in db.table_names()
    if table_exists and not recreate:
        _require_manifest(store, manifest, db_path)
        table = db.open_table(TABLE_NAME)
    else:
        # Tabulka vzniká až po manifestu: existuje-li tabulka, existuje i její manifest.
        if table_exists:
            db.drop_table(TABLE_NAME)
            print("   Existující tabulka smazána.")
        store.reset(manifest)
        table = db.create_table(TABLE_NAME, schema=make_schema(embed_func), mode="create")
        print("   Nová tabulka vytvořena.")

    # Akt a znění se zapisují před chunky, aby žádný chunk nezůstal bez svého znění.
    _register_versions(store, chunk_files.values())
    chunks = _chunks_missing_in(table, chunks)
    if not chunks:
        print("   Nic nového k indexování.")
        return

    print(f"\n4) Generuji embeddingy ({len(chunks)} chunků, batch={batch_size})...")
    vectors = _embed(embed_func, chunks, batch_size)

    print("\n5) Ukládám do LanceDB...")
    _store(table, [_row(chunk, vector) for chunk, vector in zip(chunks, vectors, strict=False)])

    print("\n6) Vytvářím ANN index (IVF_PQ)...")
    _create_ann_index(table, ndims)

    print(f"\n✓ Hotovo! DB: {db_path}, tabulka: {TABLE_NAME}, záznamy: {table.count_rows()}")


def _without_skipped(
    chunks: list[dict[str, Any]], skip_units: set[UnitRef] | None
) -> list[dict[str, Any]]:
    if not skip_units:
        return chunks
    kept = [c for c in chunks if _unit_ref(c) not in skip_units]
    print(f"   Přeskočeno {len(chunks) - len(kept)} chunků dle skip_units")
    return kept


def _connect_model(model: str, ollama_host: str) -> tuple[OllamaEmbeddings, int]:
    """Připojí embedding model a jedním zkušebním textem zjistí dimenzi jeho vektorů."""
    try:
        embed_func = OllamaEmbeddings.create(name=model, host=ollama_host)
        ndims = len(embed_func.compute_source_embeddings(["test"])[0])
    except Exception as e:
        print(f"   CHYBA: {e}", file=sys.stderr)
        print(
            f"\n   Zkontroluj:\n"
            f"   1. Ollama běží: ollama serve\n"
            f"   2. Model stažen: ollama pull {model}\n"
            f"   3. Host správný: {ollama_host}",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"   OK — dimenze vektoru: {ndims}")
    return embed_func, ndims


def _require_manifest(store: ManifestStore, required: Manifest, db_path: Path) -> None:
    """Ověří, že existující databáze vznikla ve stejném schématu a stejným modelem."""
    try:
        existing = store.manifest()
    except MissingManifestError as error:
        raise IncompatibleDatabaseError(
            f"Databáze {db_path} nemá manifest, vznikla ve starším schématu. "
            "Spusť indexer s --recreate."
        ) from error
    if existing != required:
        raise IncompatibleDatabaseError(
            f"Databáze {db_path} vznikla jinak ({_describe(existing)}), "
            f"než jak se teď indexuje ({_describe(required)}). "
            "Použij původní model, nebo spusť indexer s --recreate."
        )


def _describe(manifest: Manifest) -> str:
    return (
        f"schéma {manifest.schema_version}, model {manifest.embedding_model}, "
        f"{manifest.embedding_dimensions} dimenzí"
    )


def _register_versions(registry: VersionRegistry, chunk_files: Iterable[ChunkFile]) -> None:
    for chunk_file in chunk_files:
        registry.register(chunk_file.act, chunk_file.version)


def _chunks_missing_in(table: Any, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chunky, jejichž `id` v tabulce ještě není."""
    existing_count = table.count_rows()
    print(f"   Tabulka má {existing_count} záznamů. Přidám nové.")
    rows = table.search().select(["id"]).limit(existing_count + 1).to_list()
    existing_ids = {row["id"] for row in rows}
    new_chunks = [c for c in chunks if c["id"] not in existing_ids]
    print(f"   Nových chunků k přidání: {len(new_chunks)}")
    return new_chunks


def _embed(
    embed_func: OllamaEmbeddings, chunks: list[dict[str, Any]], batch_size: int
) -> list[list[float]]:
    """Vektory embed textů; text nad kontext modelu se zkrátí (v DB zůstává celý)."""
    t_start = time.time()
    embed_texts = [c.get("embed_text") or c["text"] for c in chunks]
    truncated = sum(1 for text in embed_texts if len(text) > MAX_EMBED_CHARS)
    if truncated:
        print(
            f"   Upozornění: {truncated} chunk(ů) zkráceno na {MAX_EMBED_CHARS} znaků pro embedding."
        )

    vectors = embed_batch(embed_func, [text[:MAX_EMBED_CHARS] for text in embed_texts], batch_size)

    t_embed = time.time() - t_start
    print(f"   Hotovo za {t_embed:.1f}s ({len(chunks) / t_embed:.1f} chunků/s)")
    return vectors


def _store(table: Any, rows: list[dict[str, Any]]) -> None:
    """Přidá řádky po dávkách (ochrana před OOM u velkých kolekcí)."""
    for i in range(0, len(rows), STORE_BATCH_SIZE):
        table.add(rows[i : i + STORE_BATCH_SIZE])
        print(f"   Uloženo {min(i + STORE_BATCH_SIZE, len(rows))}/{len(rows)}", end="\r")
    print()


def _create_ann_index(table: Any, ndims: int) -> None:
    try:
        table.create_index(
            metric="cosine",
            num_partitions=64,  # Pro ~3000 chunků stačí 64; pro 50k+ použij 256
            num_sub_vectors=ndims // 16,
        )
        print("   Index vytvořen.")
    except Exception as e:
        print(f"   Varování: index se nepodařilo vytvořit ({e}). Vyhledávání bude pomalejší.")


def _unit_ref(chunk: dict[str, Any]) -> UnitRef:
    return UnitRef(act_id=chunk["act_id"], unit=UnitKind(chunk["unit"]), number=chunk["number"])


# ---------------------------------------------------------------------------
# Dry run — ověř parsing bez embeddingů
# ---------------------------------------------------------------------------


def dry_run(chunk_paths: list[Path]) -> None:
    """Ověří chunky bez volání Ollama."""
    chunks = load_chunks(chunk_paths)
    print(f"\nCelkem chunků: {len(chunks)}")

    chars = [c["char_count"] for c in chunks]
    print(f"Průměr: {sum(chars) // len(chars)} znaků")
    print(f"Min: {min(chars)} (§ {min(chunks, key=lambda c: c['char_count'])['number']})")
    print(f"Max: {max(chars)} (§ {max(chunks, key=lambda c: c['char_count'])['number']})")

    print("\nUkázka embed_text pro § 1200:")
    c1200 = next((c for c in chunks if c["number"] == "1200"), None)
    if c1200:
        et = c1200.get("embed_text") or c1200["text"]
        print(et[:400])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _skip_entry(entry: str) -> UnitRef:
    try:
        return UnitRef.parse(entry)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main() -> None:
    ap = argparse.ArgumentParser(description="Zaindexuj zákonné chunky do LanceDB.")
    ap.add_argument("inputs", nargs="+", type=Path, help="JSON soubory z chunkeru")
    ap.add_argument(
        "--db", type=Path, default=Path("./law_db"), help="Adresář pro LanceDB (výchozí: ./law_db)"
    )
    ap.add_argument(
        "--model", default=DEFAULT_MODEL, help=f"Ollama embedding model (výchozí: {DEFAULT_MODEL})"
    )
    ap.add_argument(
        "--ollama-host", default=DEFAULT_HOST, help=f"URL Ollama API (výchozí: {DEFAULT_HOST})"
    )
    ap.add_argument(
        "--recreate", action="store_true", help="Smaž existující tabulku a vytvoř novou"
    )
    ap.add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
        help=f"Batch size pro Ollama (výchozí: {BATCH_SIZE})",
    )
    ap.add_argument(
        "--skip",
        nargs="*",
        type=_skip_entry,
        default=list(DEFAULT_SKIPPED_UNITS),
        metavar="AKT:JEDNOTKA:ČÍSLO",
        help=(
            "Jednotky k přeskočení, např. cz/sb/2012/89:paragraf:3080 "
            "(výchozí: § 3080 občanského zákoníku = seznam zrušených zákonů)"
        ),
    )
    ap.add_argument("--dry-run", action="store_true", help="Ověř chunky bez volání Ollama")
    args = ap.parse_args()

    # Ověř vstupní soubory
    for p in args.inputs:
        if not p.exists():
            print(f"Chyba: {p} neexistuje.", file=sys.stderr)
            sys.exit(1)

    try:
        if args.dry_run:
            dry_run(args.inputs)
            return

        index(
            chunk_paths=args.inputs,
            db_path=args.db,
            model=args.model,
            ollama_host=args.ollama_host,
            recreate=args.recreate,
            batch_size=args.batch_size,
            skip_units=set(args.skip) if args.skip else None,
        )
    except (ChunkFileError, IncompatibleDatabaseError) as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
