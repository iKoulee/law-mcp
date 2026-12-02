"""
Indexer zákonných chunků do LanceDB.

Načte soubory chunků z chunker_esbirka.py (formát s popisem aktu a znění,
viz chunk_file.py), nechá připojený model spočítat embeddingy a uloží je do
LanceDB. Soubory ve starém formátu (holý seznam chunků z chunker.py
a chunker_html.py) odmítne.

Model se připojuje přes embedding_backends.py; indexer sám žádné běhové
prostředí nezná a dostává hotový `EmbeddingModel`.

Vedle tabulky chunků vede v adresáři databáze soubor metadata.sqlite
(metadata_store.py) s manifestem, akty a zněními. Manifest říká, v jakém
schématu a jakým modelem databáze vznikla; do databáze bez manifestu nebo
s jiným manifestem indexer nepřidává a chce --recreate.

Použití:
    # Základní (BAAI/bge-m3 v procesu přes sentence-transformers, ve změřené revizi)
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db

    # Víc souborů najednou
    python indexer.py esbirka_sb_2012_89_chunks.json esbirka_sb_2012_90_chunks.json --db ./law_db

    # Na GPU
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db --device cuda

    # Jiný backend, model nebo host
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db \
        --backend ollama --model bge-m3 --ollama-host http://localhost:11434

    # Vyčisti DB a zaindexuj znovu
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db --recreate

    # Test bez skutečného embeddingu (ověř parsing)
    python indexer.py esbirka_sb_2012_89_chunks.json --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import lancedb
from lancedb.pydantic import LanceModel, Vector

import embedding_backends
import embedding_sentence_transformers
from chunk_file import ChunkFile, ChunkFileError, read_chunk_file
from embedding import DocumentEmbedder, EmbeddingBackendError, EmbeddingModel, Encoding
from embedding_backends import DEFAULT_OLLAMA_HOST, BackendSettings, ModelChoice
from law_model import SCHEMA_VERSION, Manifest, UnitKind, UnitRef
from metadata_store import (
    METADATA_FILE_NAME,
    ManifestStore,
    MissingManifestError,
    OutdatedManifestError,
    SqliteMetadataStore,
    VersionRegistry,
)

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

TABLE_NAME = "law_chunks"

# Výchozí model a běhové prostředí vybralo měření (docs/esbirka-integration.md, Výsledky měření).
DEFAULT_BACKEND = embedding_sentence_transformers.BACKEND
DEFAULT_MODEL = "BAAI/bge-m3"
# Revize, ve které byl model změřen. Bez --revision se načte v ní, aby index odpovídal měření.
MEASURED_REVISIONS: Mapping[str, str] = {DEFAULT_MODEL: "5617a9f61b028005a4858fdac845db406aefb181"}

# § 3080 občanského zákoníku je seznam zrušených předpisů, ne věcný obsah.
DEFAULT_SKIPPED_UNITS = (UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "3080"),)

# Počet chunků v jedné dávce pro model — příliš velká dávka zahltí RAM
BATCH_SIZE = 32

# Počet řádků v jednom zápisu do LanceDB
STORE_BATCH_SIZE = 500


class IncompatibleDatabaseError(RuntimeError):
    """Databáze vznikla v jiném schématu nebo jiným modelem, než jakým se teď indexuje."""


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def make_schema(dimensions: int) -> type[LanceModel]:
    """Vytvoří LanceModel schema s vektorem dané dimenze.

    Embedding funkci tabulka nenese: vektory počítá indexer a dotaz server,
    oba modelem z manifestu.
    """

    class LawChunk(LanceModel):
        # ignore[valid-type]: Vector(n) je volání, které vrací typ; mypy ho jako typ nepřijme.
        vector: Vector(dimensions)  # type: ignore[valid-type]

        # Text pro embedding (breadcrumb + heading + text paragrafu)
        embed_text: str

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
# Embedding po dávkách s průběhem
# ---------------------------------------------------------------------------


def embed_batch(
    embedder: DocumentEmbedder,
    texts: list[str],
    batch_size: int = BATCH_SIZE,
) -> Encoding:
    """Embeduje texty po dávkách s výpisem průběhu; pozice zkrácených textů jsou v celém vstupu."""
    vectors: list[list[float]] = []
    truncated: set[int] = set()
    total = len(texts)

    for start in range(0, total, batch_size):
        batch = texts[start : start + batch_size]
        end = min(start + batch_size, total)

        t0 = time.time()
        encoding = embedder.embed_documents(batch)
        elapsed = time.time() - t0
        speed = len(batch) / elapsed if elapsed > 0 else 0
        print(
            f"  [{end:4d}/{total}] {speed:.1f} chunků/s ({elapsed:.1f}s pro {len(batch)} chunků)",
            end="\r",
        )

        vectors.extend(encoding.vectors)
        truncated.update(start + position for position in encoding.truncated)

    print()  # newline po \r
    return Encoding(vectors=vectors, truncated=frozenset(truncated))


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
    model: EmbeddingModel,
    *,
    recreate: bool = False,
    batch_size: int = BATCH_SIZE,
    skip_units: set[UnitRef] | None = None,
) -> None:
    """
    Zaindexuje chunky do LanceDB.

    Args:
        chunk_paths: Seznam JSON souborů z chunkeru.
        db_path: Adresář pro LanceDB databázi.
        model: Připojený embedding model; jeho profil se zapíše do manifestu.
        recreate: Pokud True, smaže existující tabulku i metadata a vytvoří nové.
        batch_size: Počet chunků v jedné dávce pro model.
        skip_units: Jednotky, které se neindexují, ve všech zněních aktu a se všemi částmi
            (např. § 3080 občanského zákoníku, seznam zrušených zákonů).
    """
    print("\n1) Načítám chunky...")
    chunk_files = _read_chunk_files(chunk_paths)
    chunks = _without_skipped(_merge_chunks(chunk_files), skip_units)
    print(f"   Celkem ke zpracování: {len(chunks)} chunků")

    print(f"\n2) Připojuji LanceDB ({db_path})...")
    db = lancedb.connect(str(db_path))
    store = SqliteMetadataStore(db_path / METADATA_FILE_NAME)
    manifest = Manifest(schema_version=SCHEMA_VERSION, embedding=model.profile)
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
        schema = make_schema(model.profile.dimensions)
        table = db.create_table(TABLE_NAME, schema=schema, mode="create")
        print("   Nová tabulka vytvořena.")

    # Akt a znění se zapisují před chunky, aby žádný chunk nezůstal bez svého znění.
    _register_versions(store, chunk_files.values())
    chunks = _chunks_missing_in(table, chunks)
    if not chunks:
        print("   Nic nového k indexování.")
        return

    print(f"\n3) Generuji embeddingy ({len(chunks)} chunků, batch={batch_size})...")
    vectors = _embed(model, chunks, batch_size)

    print("\n4) Ukládám do LanceDB...")
    _store(table, [_row(chunk, vector) for chunk, vector in zip(chunks, vectors, strict=False)])

    print("\n5) Vytvářím ANN index (IVF_PQ)...")
    _create_ann_index(table, model.profile.dimensions)

    print(f"\n✓ Hotovo! DB: {db_path}, tabulka: {TABLE_NAME}, záznamy: {table.count_rows()}")


def _without_skipped(
    chunks: list[dict[str, Any]], skip_units: set[UnitRef] | None
) -> list[dict[str, Any]]:
    if not skip_units:
        return chunks
    kept = [c for c in chunks if _unit_ref(c) not in skip_units]
    print(f"   Přeskočeno {len(chunks) - len(kept)} chunků dle skip_units")
    return kept


def _require_manifest(store: ManifestStore, required: Manifest, db_path: Path) -> None:
    """Ověří, že existující databáze vznikla ve stejném schématu a stejným modelem."""
    try:
        existing = store.manifest()
    except MissingManifestError as error:
        raise IncompatibleDatabaseError(
            f"Databáze {db_path} nemá manifest, vznikla ve starším schématu. "
            "Spusť indexer s --recreate."
        ) from error
    except OutdatedManifestError as error:
        raise IncompatibleDatabaseError(
            f"Databázi {db_path} nelze doplnit. {error} Spusť indexer s --recreate."
        ) from error
    if existing != required:
        raise IncompatibleDatabaseError(
            f"Databáze {db_path} vznikla jinak ({_describe(existing)}), "
            f"než jak se teď indexuje ({_describe(required)}). "
            "Použij původní model, nebo spusť indexer s --recreate."
        )


def _describe(manifest: Manifest) -> str:
    profile = manifest.embedding
    description = (
        f"schéma {manifest.schema_version}, "
        f"model {profile.model} ({profile.backend}, verze {profile.revision}), "
        f"{profile.dimensions} dimenzí"
    )
    if not profile.query_prefix and not profile.document_prefix:
        return description
    return (
        f"{description}, prefix dotazu {profile.query_prefix!r} "
        f"a dokumentu {profile.document_prefix!r}"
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
    model: EmbeddingModel, chunks: list[dict[str, Any]], batch_size: int
) -> list[list[float]]:
    """Vektory embed textů. Co model zkrátil na svůj kontext, vypíše (v DB zůstává text celý)."""
    t_start = time.time()
    embed_texts = [c.get("embed_text") or c["text"] for c in chunks]

    encoding = embed_batch(model.embedder, embed_texts, batch_size)
    _report_truncated(model, [chunks[position]["id"] for position in sorted(encoding.truncated)])

    t_embed = time.time() - t_start
    print(f"   Hotovo za {t_embed:.1f}s ({len(chunks) / t_embed:.1f} chunků/s)")
    return encoding.vectors


def _report_truncated(model: EmbeddingModel, chunk_ids: list[str]) -> None:
    if not chunk_ids:
        return
    print(
        f"   Upozornění: {len(chunk_ids)} chunk(ů) model zkrátil na svůj kontext "
        f"({model.profile.context_tokens} tokenů). Jejich konec se do vektoru nedostal:"
    )
    for chunk_id in chunk_ids:
        print(f"     {chunk_id}")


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
    """Ověří chunky bez připojení modelu."""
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
        "--backend",
        choices=sorted(embedding_backends.BACKENDS),
        default=DEFAULT_BACKEND,
        help=f"Běhové prostředí embedding modelu (výchozí: {DEFAULT_BACKEND})",
    )
    ap.add_argument(
        "--model", default=DEFAULT_MODEL, help=f"Embedding model (výchozí: {DEFAULT_MODEL})"
    )
    ap.add_argument(
        "--revision",
        help=(
            "Revize modelu v procesu: commit, větev nebo značka "
            "(výchozí: revize, ve které byl model změřen, jinak nejnovější)"
        ),
    )
    ap.add_argument(
        "--ollama-host",
        default=DEFAULT_OLLAMA_HOST,
        help=f"URL Ollama API (výchozí: {DEFAULT_OLLAMA_HOST})",
    )
    ap.add_argument(
        "--device",
        help="Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)",
    )
    ap.add_argument(
        "--recreate", action="store_true", help="Smaž existující tabulku a vytvoř novou"
    )
    ap.add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
        help=f"Počet chunků v jedné dávce pro model (výchozí: {BATCH_SIZE})",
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
    ap.add_argument("--dry-run", action="store_true", help="Ověř chunky bez připojení modelu")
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

        print(f"Připojuji model {args.model} ({args.backend})...")
        settings = BackendSettings(ollama_host=args.ollama_host, device=args.device)
        choice = ModelChoice(
            backend=args.backend,
            model=args.model,
            revision=args.revision or MEASURED_REVISIONS.get(args.model),
        )
        model = embedding_backends.connect(choice, settings)
        index(
            chunk_paths=args.inputs,
            db_path=args.db,
            model=model,
            recreate=args.recreate,
            batch_size=args.batch_size,
            skip_units=set(args.skip) if args.skip else None,
        )
    except (ChunkFileError, IncompatibleDatabaseError, EmbeddingBackendError) as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
