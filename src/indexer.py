"""
Indexer zákonných chunků do LanceDB.

Načte soubory chunků z chunker_esbirka.py (formát s popisem aktu a znění,
viz chunk_file.py), vygeneruje embeddingy přes Ollama a uloží je do LanceDB.
Soubory ve starém formátu (holý seznam chunků z chunker.py a chunker_html.py)
odmítne.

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
from pathlib import Path
from typing import Any

import lancedb
from lancedb.embeddings import OllamaEmbeddings
from lancedb.pydantic import LanceModel, Vector

from chunk_file import ChunkFile, ChunkFileError, read_chunk_file
from law_model import UnitKind, UnitRef

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

TABLE_NAME = "law_chunks"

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
    all_chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for path in paths:
        chunks = _chunks_with_their_version(read_chunk_file(path))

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
        recreate: Pokud True, smaže existující tabulku a vytvoří novou.
        batch_size: Počet chunků v jednom Ollama volání.
        skip_units: Jednotky, které se neindexují, ve všech zněních aktu a se všemi částmi
            (např. § 3080 občanského zákoníku, seznam zrušených zákonů).
    """

    # 1) Načti chunky
    print("\n1) Načítám chunky...")
    chunks = load_chunks(chunk_paths)

    if skip_units:
        before = len(chunks)
        chunks = [c for c in chunks if _unit_ref(c) not in skip_units]
        print(f"   Přeskočeno {before - len(chunks)} chunků dle skip_units")

    print(f"   Celkem ke zpracování: {len(chunks)} chunků")

    # 2) Připoj Ollama
    print(f"\n2) Připojuji Ollama ({ollama_host}, model={model})...")
    try:
        embed_func = OllamaEmbeddings.create(name=model, host=ollama_host)
        # Otestuj spojení jedním textem
        test_vec = embed_func.compute_source_embeddings(["test"])
        ndims = len(test_vec[0])
        print(f"   OK — dimenze vektoru: {ndims}")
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

    # 3) Připoj / vytvoř LanceDB tabulku
    print(f"\n3) Připojuji LanceDB ({db_path})...")
    db = lancedb.connect(str(db_path))

    existing_tables = db.table_names()
    ChunkSchema = make_schema(embed_func)

    if TABLE_NAME in existing_tables and not recreate:
        table = db.open_table(TABLE_NAME)
        existing_count = table.count_rows()
        print(f"   Tabulka existuje ({existing_count} záznamů). Přidám nové.")
        # Přidej jen chunky které ještě nejsou v DB
        existing_ids = set(
            row["id"] for row in table.search().select(["id"]).limit(existing_count + 1).to_list()
        )
        new_chunks = [c for c in chunks if c["id"] not in existing_ids]
        print(f"   Nových chunků k přidání: {len(new_chunks)}")
        if not new_chunks:
            print("   Nic nového k indexování.")
            return
        chunks = new_chunks
    else:
        if TABLE_NAME in existing_tables and recreate:
            db.drop_table(TABLE_NAME)
            print("   Existující tabulka smazána.")
        table = db.create_table(TABLE_NAME, schema=ChunkSchema, mode="create")
        print("   Nová tabulka vytvořena.")

    # 4) Generuj embeddingy
    print(f"\n4) Generuji embeddingy ({len(chunks)} chunků, batch={batch_size})...")
    t_start = time.time()

    embed_texts = [c.get("embed_text") or c["text"] for c in chunks]

    # Zkrať texty překračující kontext modelu (celý text paragrafu zůstává v DB)
    truncated = 0
    for i, t in enumerate(embed_texts):
        if len(t) > MAX_EMBED_CHARS:
            embed_texts[i] = t[:MAX_EMBED_CHARS]
            truncated += 1
    if truncated:
        print(
            f"   Upozornění: {truncated} chunk(ů) zkráceno na {MAX_EMBED_CHARS} znaků pro embedding."
        )

    vectors = embed_batch(embed_func, embed_texts, batch_size)

    t_embed = time.time() - t_start
    print(f"   Hotovo za {t_embed:.1f}s ({len(chunks) / t_embed:.1f} chunků/s)")

    # 5) Ulož do LanceDB
    print("\n5) Ukládám do LanceDB...")
    rows = [_row(chunk, vector) for chunk, vector in zip(chunks, vectors, strict=False)]

    # Přidej po dávkách (ochrana před OOM u velkých kolekcí)
    for i in range(0, len(rows), 500):
        batch = rows[i : i + 500]
        table.add(batch)
        print(f"   Uloženo {min(i + 500, len(rows))}/{len(rows)}", end="\r")
    print()

    # 6) Vytvoř index pro rychlé vyhledávání
    print("\n6) Vytvářím ANN index (IVF_PQ)...")
    try:
        table.create_index(
            metric="cosine",
            num_partitions=64,  # Pro ~3000 chunků stačí 64; pro 50k+ použij 256
            num_sub_vectors=ndims // 16,
        )
        print("   Index vytvořen.")
    except Exception as e:
        print(f"   Varování: index se nepodařilo vytvořit ({e}). Vyhledávání bude pomalejší.")

    # 7) Výsledek
    total_rows = table.count_rows()
    print(f"\n✓ Hotovo! DB: {db_path}, tabulka: {TABLE_NAME}, záznamy: {total_rows}")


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
    except ChunkFileError as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
