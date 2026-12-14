"""
Indexer zákonných chunků do LanceDB.

Načte soubory chunků z chunker_esbirka.py, esbirka_load.py a eurlex_load.py
(formát s popisem aktu a znění, viz chunk_file.py), nechá připojený model
spočítat embeddingy a uloží je do LanceDB. Soubory ve starém formátu (holý
seznam chunků z dřívějších chunkerů) odmítne.

Model se připojuje přes embedding_backends.py; indexer sám žádné běhové
prostředí nezná a dostává hotový `EmbeddingModel`.

Vedle tabulky chunků vede v adresáři databáze soubor metadata.sqlite
(metadata_store.py) s manifestem, akty a zněními. Manifest říká, v jakém
schématu a jakým modelem databáze vznikla; do databáze bez manifestu nebo
s jiným manifestem indexer nepřidává a chce --recreate.

Opakovaný běh databázi aktualizuje: znění ze vstupu, jehož řádky se od
souboru liší (nový obsah, chybějící nebo nový chunk, jiná platnost), se
přepíše celé. Vektor se počítá jen pro text, jehož otisk obsahu databáze
ještě nemá. Znění mimo vstup zůstávají jako historie; s --catalog (katalog
vyhlášených znění z esbirka_load.py chunk) dostanou platnost z katalogu
a znění, která katalog nevede, se smažou. --catalog i --acts se zadávají
jednou za každý zdroj; každý katalog posuzuje a nahrazuje jen svůj zdroj
a dva katalogy téhož zdroje indexer odmítne dřív, než cokoli změní.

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

    # Měsíční aktualizace celé Sbírky: soubory chunků a katalog z esbirka_load.py chunk
    python indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json

    # Vyčisti DB a zaindexuj znovu
    python indexer.py esbirka_sb_2012_89_chunks.json --db ./law_db --recreate

    # Test bez skutečného embeddingu (ověř parsing)
    python indexer.py esbirka_sb_2012_89_chunks.json --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import lancedb
from lancedb.pydantic import LanceModel, Vector

import embedding_backends
from act_aliases import DEFAULT_ALIASES_FILE, AliasError, Aliases, read_aliases
from act_catalog import ActCatalog, ActCatalogFileError, read_act_catalog
from chunk_file import ChunkFile, ChunkFileError, read_chunk_file
from chunk_table import (
    VECTOR_INDEX_TYPE,
    ChunkTable,
    RowFingerprint,
    VersionFingerprint,
    VersionRowHistory,
    VersionRowWriter,
)
from default_model import DEFAULT_BACKEND, DEFAULT_MODEL, model_choice
from embedding import DocumentEmbedder, EmbeddingBackendError, EmbeddingModel, Encoding
from embedding_backends import DEFAULT_OLLAMA_HOST, BackendSettings
from fulltext_analysis import ANALYZER, search_terms
from law_model import SCHEMA_VERSION, Manifest, UnitKind, UnitRef
from metadata_migrations import MIGRATIONS, Migration, NewerMetadataError
from metadata_store import (
    METADATA_FILE_NAME,
    KnownVersions,
    ManifestStore,
    MissingManifestError,
    OutdatedManifestError,
    SqliteMetadataStore,
    VersionRegistry,
)
from outline import outline_of
from version_catalog import (
    CatalogFileError,
    CatalogReview,
    ImplausibleCatalogError,
    VersionCatalog,
    read_catalog,
)

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

TABLE_NAME = "law_chunks"

# § 3080 občanského zákoníku je seznam zrušených předpisů, ne věcný obsah.
DEFAULT_SKIPPED_UNITS = (UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "3080"),)

# Počet chunků v jedné dávce pro model — příliš velká dávka zahltí RAM
BATCH_SIZE = 32

# Jak dlouho zůstane verze tabulky, kterou zápis vystřídal. Server čte poslední verzi,
# ale dotaz, který začal před zápisem, dočítá tu předchozí; trvá nanejvýš sekundy.
VERSION_GRACE = timedelta(seconds=30)


class IncompatibleDatabaseError(RuntimeError):
    """Databáze vznikla v jiném schématu nebo jiným modelem, než jakým se teď indexuje."""


class DuplicateCatalogError(ValueError):
    """Dva katalogy téhož zdroje: nedá se říct, který z nich platí."""


class SourceCatalog(Protocol):
    """Katalog jednoho zdroje (znění nebo aktů)."""

    @property
    def source_system(self) -> str: ...


@dataclass(frozen=True)
class IndexSummary:
    """Co běh indexeru v databázi změnil; znění jsou jejich identifikátory."""

    new: list[str]  # znění ze vstupu, která databáze neznala
    changed: list[str]  # znění ze vstupu, jejichž řádky se přepsaly
    unchanged: int  # znění ze vstupu, která databáze už měla stejná
    revalidated: list[str]  # znění mimo vstup s platností z katalogu
    withdrawn: list[str]  # znění mimo vstup, která katalog nevede, smazaná
    embedded: int  # spočítané vektory
    reused: int  # chunky, které dostaly vektor uložený v databázi
    truncated: list[str]  # chunky, jejichž text model zkrátil na svůj kontext

    @property
    def changes_anything(self) -> bool:
        return bool(self.new or self.changed or self.revalidated or self.withdrawn)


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

        # Termy embed textu pro fulltextový index (fulltext_analysis), oddělené mezerou
        search_text: str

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
        duplicates = _duplicates(chunk_file, seen_ids)
        _report_file(path, chunk_file, duplicates)
        all_chunks.extend(_unique_chunks(chunk_file, duplicates))
    return all_chunks


ChunkFileReader = Callable[[Path], ChunkFile]


@dataclass(frozen=True)
class _InputFile:
    """Soubor vstupu a pořadí jeho chunků (od 0), jejichž `id` měl už dřívější soubor."""

    path: Path
    duplicates: frozenset[int]


def _survey(paths: list[Path], read: ChunkFileReader) -> dict[str, list[_InputFile]]:
    """Přečte celý vstup a vrátí jeho soubory po zněních, v pořadí prvního souboru znění.

    Vadný soubor se tak odmítne dřív, než se v databázi cokoli změní. Chunky se
    nedrží: znění se přečte znovu, až se zapisuje, takže v paměti je vždy jen jedno.
    """
    by_version: dict[str, list[_InputFile]] = {}
    seen_ids: set[str] = set()
    for path in paths:
        chunk_file = read(path)
        duplicates = _duplicates(chunk_file, seen_ids)
        _report_file(path, chunk_file, duplicates)
        version_files = by_version.setdefault(chunk_file.version.version_id, [])
        version_files.append(_InputFile(path, duplicates))
    return by_version


def _duplicates(chunk_file: ChunkFile, seen_ids: set[str]) -> frozenset[int]:
    """Pořadí chunků souboru, jejichž `id` už je mezi `seen_ids`; doplní do nich ostatní."""
    duplicates: set[int] = set()
    for position, chunk in enumerate(chunk_file.chunks):
        if chunk["id"] in seen_ids:
            duplicates.add(position)
        seen_ids.add(chunk["id"])
    return frozenset(duplicates)


def _unique_chunks(chunk_file: ChunkFile, duplicates: frozenset[int]) -> list[dict[str, Any]]:
    return [
        chunk
        for position, chunk in enumerate(_chunks_with_their_version(chunk_file))
        if position not in duplicates
    ]


def _report_file(path: Path, chunk_file: ChunkFile, duplicates: frozenset[int]) -> None:
    print(
        f"  {path.name}: {len(chunk_file.chunks)} chunků"
        + (f" ({len(duplicates)} duplikátů přeskočeno)" if duplicates else "")
    )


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
    return {"vector": vector} | _columns(chunk)


def _columns(chunk: dict[str, Any]) -> dict[str, Any]:
    """Sloupce řádku chunku kromě vektoru, jak se uloží do tabulky."""
    embed_text = chunk.get("embed_text") or chunk["text"]
    return {
        "embed_text": embed_text,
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
        "search_text": " ".join(search_terms(embed_text)),
    }


def index(
    chunk_paths: list[Path],
    db_path: Path,
    model: EmbeddingModel,
    *,
    recreate: bool = False,
    batch_size: int = BATCH_SIZE,
    skip_units: set[UnitRef] | None = None,
    catalogs: Sequence[VersionCatalog] = (),
    allowed_withdrawals: int = 0,
    aliases: Aliases | None = None,
    act_catalogs: Sequence[ActCatalog] = (),
    version_grace: timedelta = VERSION_GRACE,
    migrations: Sequence[Migration] = MIGRATIONS,
    read: ChunkFileReader = read_chunk_file,
) -> IndexSummary:
    """
    Zaindexuje chunky do LanceDB a vrátí souhrn toho, co se změnilo.

    Každé znění ze vstupu bude v databázi právě tak, jak je v jeho souboru:
    znění, jehož řádky se od souboru liší, se přepíše celé. Text, jehož otisk
    obsahu databáze už má, dostane uložený vektor. Znění, která ve vstupu
    nejsou, zůstávají; katalog jim upraví platnost a stažená smaže.

    Args:
        chunk_paths: Seznam JSON souborů z chunkeru.
        db_path: Adresář pro LanceDB databázi.
        model: Připojený embedding model; jeho profil se zapíše do manifestu.
        recreate: Pokud True, smaže existující tabulku i metadata a vytvoří nové.
        batch_size: Počet chunků v jedné dávce pro model.
        skip_units: Jednotky, které se neindexují, ve všech zněních aktu a se všemi částmi
            (např. § 3080 občanského zákoníku, seznam zrušených zákonů).
        catalogs: Znění, která zdroje vyhlašují, s jejich platností; každý katalog posoudí
            jen znění svého zdroje.
        allowed_withdrawals: Kolik znění smí každý katalog smazat i nad meze, podle kterých
            se pozná neúplný katalog.
        aliases: Zkratky a ustálené názvy aktů; nahradí uložené. Bez nich uložené zůstanou.
        act_catalogs: Všechny akty zdrojů a jejich novely; každý nahradí uložený katalog
            svého zdroje. Katalogy ostatních zdrojů zůstanou.
        version_grace: Jak dlouho po zápisu zůstane verze tabulky, kterou zápis vystřídal,
            aby ji mohl dočíst dotaz serveru, který začal před ním.
        migrations: Kroky migrace metadat; existující databázi se doplní ty, které nemá.
        read: Čte soubor chunků; každý se čte dvakrát, při kontrole vstupu a při zápisu.
    """
    _require_one_per_source(catalogs)
    _require_one_per_source(act_catalogs)
    print("\n1) Kontroluji soubory chunků...")
    files_by_version = _survey(chunk_paths, read)
    print(f"   Celkem znění: {len(files_by_version)}")

    print(f"\n2) Připojuji LanceDB ({db_path})...")
    store = SqliteMetadataStore(db_path / METADATA_FILE_NAME, migrations)
    db = lancedb.connect(str(db_path))
    manifest = Manifest(schema_version=SCHEMA_VERSION, embedding=model.profile, analyzer=ANALYZER)
    if TABLE_NAME in db.table_names() and not recreate:
        table = _open_existing_table(db, store, manifest, db_path)
    else:
        table = _recreate_table(db, store, manifest)
    # Neúplný katalog se odmítne dřív, než se v databázi cokoli změní.
    review = _review_catalogs(catalogs, store, set(files_by_version), allowed_withdrawals)

    if aliases is not None:
        store.replace_aliases(aliases)
    for act_catalog in act_catalogs:
        store.replace_act_catalog(act_catalog)
    chunk_table = ChunkTable(table)
    print(f"   Tabulka má {chunk_table.count_rows()} záznamů.")
    stored = chunk_table.fingerprints()
    writer = _VersionWriter(model, chunk_table, stored, batch_size)
    version_input = _VersionInput(read, store, skip_units)
    print("\n3) Zapisuji znění, která se od databáze liší...")
    changed = [
        version_id
        for version_id, files in files_by_version.items()
        if writer.write_if_changed(version_id, version_input.chunks(files))
    ]
    print(f"   Zapsaná znění: {len(changed)}")
    _apply_review(review, store, chunk_table)
    summary = IndexSummary(
        new=[version_id for version_id in changed if version_id not in stored],
        changed=[version_id for version_id in changed if version_id in stored],
        unchanged=len(files_by_version) - len(changed),
        revalidated=[version.version_id for version in review.revalidated],
        withdrawn=[version.version_id for version in review.withdrawn],
        embedded=writer.embedded,
        reused=writer.reused,
        truncated=writer.truncated,
    )
    _report(summary)
    if not summary.changes_anything:
        print("   Nic nového k indexování.")
        return summary

    print(
        f"\n4) Slučuji soubory tabulky, vytvářím fulltextový a ANN index ({VECTOR_INDEX_TYPE}) "
        f"a mažu verze tabulky vystřídané před víc než {version_grace.total_seconds():g} s..."
    )
    chunk_table.compact()
    chunk_table.build_fulltext_index()
    _build_vector_index(chunk_table)
    chunk_table.remove_versions_superseded_before(datetime.now() - version_grace)

    print(f"\n✓ Hotovo! DB: {db_path}, tabulka: {TABLE_NAME}, záznamy: {table.count_rows()}")
    return summary


def _report(summary: IndexSummary) -> None:
    print("\nSouhrn:")
    print(
        f"   Znění nová: {len(summary.new)}, změněná: {len(summary.changed)}, "
        f"beze změny: {summary.unchanged}, s novou platností: {len(summary.revalidated)}, "
        f"stažená: {len(summary.withdrawn)}"
    )
    print(f"   Vektory spočítané: {summary.embedded}, převzaté z databáze: {summary.reused}")
    for label, version_ids in (
        ("Nové znění", summary.new),
        ("Změněné znění", summary.changed),
        ("Nová platnost", summary.revalidated),
        ("Stažené znění", summary.withdrawn),
    ):
        for version_id in version_ids:
            print(f"   {label}: {version_id}")


def _open_existing_table(db: Any, store: ManifestStore, manifest: Manifest, db_path: Path) -> Any:
    """Existující tabulka chunků, ověřená proti manifestu."""
    _require_manifest(store, manifest, db_path)
    _migrate(store, db_path)
    return db.open_table(TABLE_NAME)


def _recreate_table(db: Any, store: ManifestStore, manifest: Manifest) -> Any:
    """Nová prázdná tabulka chunků s novým manifestem; existující tabulku smaže."""
    # Tabulka vzniká až po manifestu: existuje-li tabulka, existuje i její manifest.
    if TABLE_NAME in db.table_names():
        db.drop_table(TABLE_NAME)
        print("   Existující tabulka smazána.")
    store.reset(manifest)
    print("   Nová tabulka vytvořena.")
    schema = make_schema(manifest.embedding.dimensions)
    return db.create_table(TABLE_NAME, schema=schema, mode="create")


class _VersionInput:
    """Chunky jednoho znění ze vstupu, přečtené znovu až při jeho zápisu."""

    def __init__(
        self, read: ChunkFileReader, registry: VersionRegistry, skip_units: set[UnitRef] | None
    ) -> None:
        self._read = read
        self._registry = registry
        self._skip_units = skip_units

    def chunks(self, files: list[_InputFile]) -> list[dict[str, Any]]:
        """Chunky znění ze všech jeho souborů; akt a znění se přitom zaregistrují.

        Akt a znění se zapisují před chunky, aby žádný chunk nezůstal bez svého znění.
        """
        chunk_files = [self._read(file.path) for file in files]
        _register_versions(self._registry, chunk_files)
        chunks = [
            chunk
            for file, chunk_file in zip(files, chunk_files, strict=True)
            for chunk in _unique_chunks(chunk_file, file.duplicates)
        ]
        return _without_skipped(chunks, self._skip_units)


def _require_one_per_source(catalogs: Sequence[SourceCatalog]) -> None:
    sources = Counter(catalog.source_system for catalog in catalogs)
    repeated = sorted(source for source, count in sources.items() if count > 1)
    if repeated:
        raise DuplicateCatalogError(f"Víc katalogů téhož zdroje: {', '.join(repeated)}.")


def _review_catalogs(
    catalogs: Sequence[VersionCatalog],
    store: KnownVersions,
    input_versions: set[str],
    allowed_withdrawals: int,
) -> CatalogReview:
    """Znění mimo vstup, která katalog jejich zdroje vede s jinou platností nebo už nevede.

    Platnost znění ze vstupu dává jeho soubor. Bez katalogů se nic nemění.
    """
    reviews = [
        _review_catalog(catalog, store, input_versions, allowed_withdrawals) for catalog in catalogs
    ]
    return CatalogReview(
        revalidated=[version for review in reviews for version in review.revalidated],
        withdrawn=[version for review in reviews for version in review.withdrawn],
    )


def _review_catalog(
    catalog: VersionCatalog,
    store: KnownVersions,
    input_versions: set[str],
    allowed_withdrawals: int,
) -> CatalogReview:
    known = [
        version
        for version in store.versions_from(catalog.source_system)
        if version.version_id not in input_versions
    ]
    return catalog.review(known, allowed_withdrawals=allowed_withdrawals)


def _apply_review(
    review: CatalogReview, store: KnownVersions, chunk_table: VersionRowHistory
) -> None:
    """Znění s jinou platností dá platnost z katalogu, stažená znění smaže."""
    for version in review.revalidated:
        chunk_table.set_validity(version.version_id, version.valid_from, version.valid_to)
        store.update(version)
    for version in review.withdrawn:
        chunk_table.remove_version(version.version_id)
        store.remove(version.version_id)


def _without_skipped(
    chunks: list[dict[str, Any]], skip_units: set[UnitRef] | None
) -> list[dict[str, Any]]:
    if not skip_units:
        return chunks
    return [c for c in chunks if _unit_ref(c) not in skip_units]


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


def _migrate(store: ManifestStore, db_path: Path) -> None:
    """Doplní metadata databáze na revizi, kterou zná tento kód."""
    try:
        store.migrate()
    except NewerMetadataError as error:
        raise IncompatibleDatabaseError(f"Databázi {db_path} nelze doplnit. {error}") from error


def _describe(manifest: Manifest) -> str:
    profile = manifest.embedding
    description = (
        f"schéma {manifest.schema_version}, "
        f"model {profile.model} ({profile.backend}, verze {profile.revision}), "
        f"{profile.dimensions} dimenzí, analýza textu {manifest.analyzer}"
    )
    if not profile.query_prefix and not profile.document_prefix:
        return description
    return (
        f"{description}, prefix dotazu {profile.query_prefix!r} "
        f"a dokumentu {profile.document_prefix!r}"
    )


def _register_versions(registry: VersionRegistry, chunk_files: Iterable[ChunkFile]) -> None:
    for chunk_file in chunk_files:
        registry.register(
            chunk_file.act,
            chunk_file.version,
            outline_of(chunk_file.chunks),
            references=chunk_file.references,
        )


def _fingerprint(version_chunks: list[dict[str, Any]]) -> VersionFingerprint:
    return {chunk["id"]: RowFingerprint.of(_columns(chunk)) for chunk in version_chunks}


class _VersionWriter:
    """Zapisuje řádky změněných znění.

    Text, jehož otisk obsahu už tabulka má (nezměněný paragraf v novém znění,
    text zapsaný dřív v tomtéž běhu), dostane uložený vektor místo nového embeddingu.
    """

    def __init__(
        self,
        model: EmbeddingModel,
        chunk_table: VersionRowWriter,
        stored: dict[str, VersionFingerprint],
        batch_size: int,
    ) -> None:
        self._model = model
        self._table = chunk_table
        self._batch_size = batch_size
        self._stored = stored
        self._known_hashes = {
            row.content_hash for version in stored.values() for row in version.values()
        }
        self.embedded = 0  # spočítané vektory
        self.reused = 0  # chunky, které dostaly uložený vektor
        self.truncated: list[str] = []  # chunky, jejichž text model zkrátil

    def write_if_changed(self, version_id: str, chunks: list[dict[str, Any]]) -> bool:
        """Zapíše znění, jehož řádky v tabulce chybí nebo se od vstupu liší; vrátí, jestli psal."""
        if _fingerprint(chunks) == self._stored.get(version_id, {}):
            return False
        self.write(version_id, chunks)
        return True

    def write(self, version_id: str, chunks: list[dict[str, Any]]) -> None:
        hashes = {chunk["content_hash"] for chunk in chunks}
        vectors = self._table.vectors(hashes & self._known_hashes)
        self.reused += sum(1 for chunk in chunks if chunk["content_hash"] in vectors)
        vectors |= self._embed_missing([c for c in chunks if c["content_hash"] not in vectors])
        rows = [_row(chunk, vectors[chunk["content_hash"]]) for chunk in chunks]
        self._table.replace_version(version_id, rows)
        self._known_hashes |= hashes

    def _embed_missing(self, chunks: list[dict[str, Any]]) -> dict[str, list[float]]:
        """Vektory textů bez uloženého vektoru; stejný text se embeduje jednou."""
        by_text: dict[str, list[dict[str, Any]]] = {}
        for chunk in chunks:
            by_text.setdefault(chunk["content_hash"], []).append(chunk)
        if not by_text:
            return {}
        embedding = _embed(self._model, list(by_text.values()), self._batch_size)
        self.embedded += len(by_text)
        self.truncated.extend(embedding.truncated_chunk_ids)
        return dict(zip(by_text, embedding.vectors, strict=True))


@dataclass(frozen=True)
class _GroupEmbedding:
    vectors: list[list[float]]  # vektor každé skupiny chunků se stejným textem
    truncated_chunk_ids: list[str]  # chunky všech skupin, jejichž text model zkrátil


def _embed(
    model: EmbeddingModel, same_text_groups: list[list[dict[str, Any]]], batch_size: int
) -> _GroupEmbedding:
    """Vektor pro každou skupinu chunků se stejným embed textem.

    Co model zkrátil na svůj kontext, vypíše u všech chunků skupiny (v DB zůstává text celý).
    """
    t_start = time.time()
    embed_texts = [group[0].get("embed_text") or group[0]["text"] for group in same_text_groups]

    encoding = embed_batch(model.embedder, embed_texts, batch_size)
    truncated = [
        chunk["id"]
        for position in sorted(encoding.truncated)
        for chunk in same_text_groups[position]
    ]
    _report_truncated(model, truncated)

    t_embed = time.time() - t_start
    # Hodiny s hrubým rozlišením naměří u malého znění nulu.
    speed = len(embed_texts) / t_embed if t_embed > 0 else 0
    print(f"   Hotovo za {t_embed:.1f}s ({speed:.1f} chunků/s)")
    return _GroupEmbedding(vectors=encoding.vectors, truncated_chunk_ids=truncated)


def _report_truncated(model: EmbeddingModel, chunk_ids: list[str]) -> None:
    if not chunk_ids:
        return
    print(
        f"   Upozornění: {len(chunk_ids)} chunk(ů) model zkrátil na svůj kontext "
        f"({model.profile.context_tokens} tokenů). Jejich konec se do vektoru nedostal:"
    )
    for chunk_id in chunk_ids:
        print(f"     {chunk_id}")


def _build_vector_index(chunk_table: ChunkTable) -> None:
    """ANN index; bez něj server hledá přesně, jen pomaleji (malá tabulka na index nestačí)."""
    try:
        chunk_table.build_vector_index()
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


def main(arguments: Sequence[str] | None = None) -> None:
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
    ap.add_argument(
        "--catalog",
        type=Path,
        action="append",
        default=[],
        help=(
            "Katalog znění, která zdroj vyhlašuje (z esbirka_load.py chunk): znění mimo vstup "
            "dostanou platnost z katalogu a znění, která katalog nevede, se smažou; "
            "opakuje se pro každý zdroj"
        ),
    )
    ap.add_argument(
        "--allow-withdrawals",
        type=int,
        default=0,
        metavar="POČET",
        help=(
            "Kolik znění smí katalog smazat, i když je to víc, než podle čeho se pozná neúplný "
            "katalog (výchozí: 0, platí jen meze)"
        ),
    )
    ap.add_argument(
        "--aliases",
        type=Path,
        default=DEFAULT_ALIASES_FILE,
        help="Soubor se zkratkami a ustálenými názvy aktů (výchozí: aliases.toml v repozitáři)",
    )
    ap.add_argument(
        "--acts",
        type=Path,
        action="append",
        default=[],
        help=(
            "Katalog všech aktů a jejich novel (z esbirka_load.py acts); nahradí uložený katalog "
            "téhož zdroje, katalogy jiných zdrojů a bez něj uložený zůstanou; "
            "opakuje se pro každý zdroj"
        ),
    )
    ap.add_argument("--dry-run", action="store_true", help="Ověř chunky bez připojení modelu")
    args = ap.parse_args(arguments)

    # Ověř vstupní soubory
    for path in [*args.inputs, *args.catalog, *args.acts]:
        if not path.exists():
            print(f"Chyba: {path} neexistuje.", file=sys.stderr)
            sys.exit(1)

    try:
        if args.dry_run:
            dry_run(args.inputs)
            return

        catalogs = [read_catalog(path) for path in args.catalog]
        aliases = read_aliases(args.aliases)
        act_catalogs = [read_act_catalog(path) for path in args.acts]
        print(f"Připojuji model {args.model} ({args.backend})...")
        settings = BackendSettings(ollama_host=args.ollama_host, device=args.device)
        choice = model_choice(args.backend, args.model, args.revision)
        model = embedding_backends.connect(choice, settings)
        index(
            chunk_paths=args.inputs,
            db_path=args.db,
            model=model,
            recreate=args.recreate,
            batch_size=args.batch_size,
            skip_units=set(args.skip) if args.skip else None,
            catalogs=catalogs,
            allowed_withdrawals=args.allow_withdrawals,
            aliases=aliases,
            act_catalogs=act_catalogs,
        )
    except (
        AliasError,
        ActCatalogFileError,
        ChunkFileError,
        CatalogFileError,
        DuplicateCatalogError,
        ImplausibleCatalogError,
        IncompatibleDatabaseError,
        EmbeddingBackendError,
    ) as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
