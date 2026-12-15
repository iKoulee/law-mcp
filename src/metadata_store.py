"""Úložiště metadat databáze: manifest, akty a jejich znění.

Chunky s vektory drží LanceDB; tady je to, co se k nim dohledává podle aktu
a znění, a manifest, podle kterého se pozná, čím databáze vznikla.
`SqliteMetadataStore` ukládá do jednoho souboru SQLite v adresáři databáze.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import astuple
from pathlib import Path
from typing import Protocol

from act_catalog import ActCatalog
from embedding import EmbeddingProfile
from law_model import (
    SCHEMA_VERSION,
    Act,
    ActVersion,
    Amendment,
    ApplicationDay,
    ApplicationKind,
    Correction,
    Division,
    Manifest,
    OutlineEntry,
    Reference,
    ReferenceKind,
    UnitChange,
    UnitChangeKind,
    UnitKind,
    VersionReference,
)
from metadata_migrations import (
    APPLICATION_REVISION,
    MIGRATIONS,
    REFERENCE_REVISION,
    REPEAL_REVISION,
    UNIT_HISTORY_REVISION,
    Migration,
    migrate,
    revision,
)

METADATA_FILE_NAME = "metadata.sqlite"

_MANIFEST_TABLE = "manifest"
_FOREIGN_KEYS_ON = "PRAGMA foreign_keys = ON"
_FOREIGN_KEYS_OFF = "PRAGMA foreign_keys = OFF"

# Schéma revize 0; co přibylo později, přidávají kroky v metadata_migrations.
# Pořadí sloupců odpovídá pořadí polí v Manifest (s rozepsaným EmbeddingProfile), Act,
# ActVersion a OutlineEntry (s rozepsaným Division).
_SCHEMA = """
    CREATE TABLE manifest (
        id                       INTEGER PRIMARY KEY CHECK (id = 1),
        schema_version           INTEGER NOT NULL,
        embedding_backend        TEXT    NOT NULL,
        embedding_model          TEXT    NOT NULL,
        embedding_revision       TEXT    NOT NULL,
        embedding_dimensions     INTEGER NOT NULL CHECK (embedding_dimensions > 0),
        embedding_context_tokens INTEGER NOT NULL,
        query_prefix             TEXT    NOT NULL,
        document_prefix          TEXT    NOT NULL,
        analyzer                 TEXT    NOT NULL
    ) STRICT;

    CREATE TABLE act (
        act_id        TEXT PRIMARY KEY,
        source_system TEXT NOT NULL,
        source_key    TEXT NOT NULL,
        source_iri    TEXT NOT NULL,
        jurisdiction  TEXT NOT NULL,
        collection    TEXT,
        year          INTEGER,
        number        TEXT,
        citation      TEXT NOT NULL,
        title         TEXT NOT NULL,
        UNIQUE (source_system, source_key)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX act_citation ON act (citation);

    CREATE TABLE version (
        version_id     TEXT PRIMARY KEY,
        act_id         TEXT NOT NULL REFERENCES act (act_id),
        valid_from     TEXT NOT NULL,
        valid_to       TEXT,
        is_promulgated INTEGER NOT NULL CHECK (is_promulgated IN (0, 1)),
        source_iri     TEXT NOT NULL,
        retrieved_on   TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX version_act ON version (act_id, valid_from);

    CREATE TABLE division (
        version_id TEXT    NOT NULL REFERENCES version (version_id),
        position   INTEGER NOT NULL,
        path       TEXT    NOT NULL,
        label      TEXT    NOT NULL,
        heading    TEXT    NOT NULL,
        depth      INTEGER NOT NULL,
        first_unit TEXT    NOT NULL,
        last_unit  TEXT    NOT NULL,
        unit_count INTEGER NOT NULL,
        PRIMARY KEY (version_id, position)
    ) STRICT, WITHOUT ROWID;

    -- Aliasy mohou jmenovat i akt, který databáze (zatím) nemá, proto bez cizího klíče.
    CREATE TABLE alias (
        act_id   TEXT    NOT NULL,
        position INTEGER NOT NULL,
        alias    TEXT    NOT NULL,
        PRIMARY KEY (act_id, position)
    ) STRICT, WITHOUT ROWID;

    -- Katalog všech aktů zdroje, i těch, které index nemá (novely, zrušené předpisy).
    CREATE TABLE catalog_act (
        act_id        TEXT PRIMARY KEY,
        source_system TEXT NOT NULL,
        source_key    TEXT NOT NULL,
        source_iri    TEXT NOT NULL,
        jurisdiction  TEXT NOT NULL,
        collection    TEXT,
        year          INTEGER,
        number        TEXT,
        citation      TEXT NOT NULL,
        title         TEXT NOT NULL
    ) STRICT, WITHOUT ROWID;

    CREATE TABLE amendment (
        amending_act_id TEXT NOT NULL,
        amended_act_id  TEXT NOT NULL,
        effective_from  TEXT NOT NULL,
        PRIMARY KEY (amended_act_id, effective_from, amending_act_id)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX amendment_by ON amendment (amending_act_id);
"""
# Po jednom příkazu, protože executescript by transakci před skriptem potvrdil.
_SCHEMA_STATEMENTS = [statement for statement in _SCHEMA.split(";") if statement.strip()]
_MANIFEST_COLUMNS = (
    "schema_version, embedding_backend, embedding_model, embedding_revision, "
    "embedding_dimensions, embedding_context_tokens, query_prefix, document_prefix, analyzer"
)
_ACT_COLUMNS = (
    "act_id, source_system, source_key, source_iri, jurisdiction, collection, year, number, "
    "citation, title"
)
_ACT_UPDATE = ", ".join(f"{column} = excluded.{column}" for column in _ACT_COLUMNS.split(", ")[1:])
_VERSION_COLUMNS = (
    "version_id, act_id, valid_from, valid_to, is_promulgated, source_iri, retrieved_on"
)
_AMENDMENT_COLUMNS = "amending_act_id, amended_act_id, effective_from"
_UNIT_CHANGE_COLUMNS = "act_id, unit, number, effective_from, amending_act_id, kind"
_REFERENCE_COLUMNS = "unit, number, target_act_id, target_unit, target_number, kind, citation"
_SOURCE_CATALOG = "SELECT act_id FROM catalog_act WHERE source_system = ?"
_CORRECTION_COLUMNS = "act_id, published_on, source_key, source_iri"
_APPLICATION_DAY_COLUMNS = "act_id, day, kind, provision"
_DIVISION_COLUMNS = "path, label, heading, depth, first_unit, last_unit, unit_count"


class MissingManifestError(LookupError):
    """Databáze nemá manifest: ještě nevznikla, nebo vznikla před zavedením manifestu."""


class OutdatedManifestError(LookupError):
    """Manifest zapsalo jiné schéma databáze, než se kterým pracuje tento kód."""

    def __init__(self, schema_version: int) -> None:
        super().__init__(
            f"Databáze vznikla ve schématu {schema_version}, "
            f"tento kód pracuje se schématem {SCHEMA_VERSION}."
        )
        self.schema_version = schema_version


class OutdatedMetadataError(LookupError):
    """Metadata databáze nemají revizi, kterou čtený údaj potřebuje; doplní ji aktualizace."""

    def __init__(self, revision: int, required_revision: int) -> None:
        super().__init__(
            f"Metadata databáze jsou v revizi {revision}, tento údaj potřebuje revizi "
            f"{required_revision}. Spusť nad databází law_update.py (nebo indexer.py): "
            "metadata doplní bez přepočtu vektorů."
        )
        self.revision = revision
        self.required_revision = required_revision


class ManifestStore(Protocol):
    """Co potřebuje ten, kdo zakládá databázi, ověřuje, že do ní smí zapisovat, a doplňuje
    její metadata."""

    def manifest(self) -> Manifest: ...

    def reset(self, manifest: Manifest) -> None: ...

    def migrate(self) -> None: ...


class VersionRegistry(Protocol):
    """Co potřebuje ten, kdo do databáze přidává chunky nějakého znění."""

    def register(
        self,
        act: Act,
        version: ActVersion,
        outline: Sequence[OutlineEntry] = (),
        *,
        references: Sequence[Reference] = (),
    ) -> None: ...


class KnownVersions(Protocol):
    """Co potřebuje ten, kdo známá znění srovnává s katalogem jejich zdroje."""

    def versions_from(self, source_system: str) -> list[ActVersion]: ...

    def update(self, version: ActVersion) -> None: ...

    def remove(self, version_id: str) -> None: ...


class SqliteMetadataStore:
    """Manifest, akty a znění v souboru SQLite."""

    def __init__(self, path: Path, migrations: Sequence[Migration] = MIGRATIONS) -> None:
        self._path = path
        self._migrations = migrations

    def manifest(self) -> Manifest:
        if not self._path.exists():
            raise MissingManifestError(f"{self._path} neexistuje.")
        with self._transaction() as connection:
            if not _has_table(connection, _MANIFEST_TABLE):
                raise MissingManifestError(f"{self._path} neobsahuje manifest.")
            # Jiné schéma má i jiné sloupce manifestu, proto se nejdřív čte jen jeho verze.
            (stored_version,) = connection.execute("SELECT schema_version FROM manifest").fetchone()
            if stored_version != SCHEMA_VERSION:
                raise OutdatedManifestError(stored_version)
            row = connection.execute(f"SELECT {_MANIFEST_COLUMNS} FROM manifest").fetchone()
        schema_version, *profile, analyzer = row
        return Manifest(
            schema_version=schema_version, embedding=EmbeddingProfile(*profile), analyzer=analyzer
        )

    def reset(self, manifest: Manifest) -> None:
        """Založí prázdnou databázi metadat s daným manifestem; dosavadní obsah zahodí."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._schema_change() as connection:
            _drop_tables(connection)
            connection.execute("PRAGMA user_version = 0")
            for statement in _SCHEMA_STATEMENTS:
                connection.execute(statement)
            connection.execute(
                f"INSERT INTO manifest (id, {_MANIFEST_COLUMNS}) "
                "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (manifest.schema_version, *astuple(manifest.embedding), manifest.analyzer),
            )
            migrate(connection, self._migrations)

    def migrate(self) -> None:
        """Doplní databázi kroky migrace, které ještě nemá; data zůstanou.

        Raises:
            NewerMetadataError: Metadata zapsal novější kód.
        """
        with self._schema_change() as connection:
            migrate(connection, self._migrations)

    def revision(self) -> int:
        """Revize metadat databáze (viz metadata_migrations)."""
        with self._transaction() as connection:
            return revision(connection)

    def require_revision(self, required: int) -> None:
        """Ověří, že databáze má údaje revize `required`; čtenáři je volají před čtením.

        Raises:
            OutdatedMetadataError: Databáze je ve starší revizi.
        """
        stored = self.revision()
        if stored < required:
            raise OutdatedMetadataError(stored, required)

    def register(
        self,
        act: Act,
        version: ActVersion,
        outline: Sequence[OutlineEntry] = (),
        *,
        references: Sequence[Reference] = (),
    ) -> None:
        """Zapíše akt, znění, jeho členění a odkazy; co databáze o aktu a znění ví, nahradí.

        Databáze starší revize odkazy nepřijme; indexer ji před zápisem převede.
        """
        with self._transaction() as connection:
            # Členění a odkazy odkazují na znění, které INSERT OR REPLACE nejdřív smaže.
            _delete_version_details(connection, version.version_id)
            # INSERT OR REPLACE by akt nejdřív smazal, a to cizí klíč jeho znění nedovolí.
            connection.execute(
                f"INSERT INTO act ({_ACT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                f"ON CONFLICT (act_id) DO UPDATE SET {_ACT_UPDATE}",
                astuple(act),
            )
            connection.execute(
                f"INSERT OR REPLACE INTO version ({_VERSION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                astuple(version),
            )
            connection.executemany(
                f"INSERT INTO division (version_id, position, {_DIVISION_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    (version.version_id, position, *_division_row(entry))
                    for position, entry in enumerate(outline)
                ),
            )
            if revision(connection) >= REFERENCE_REVISION:
                connection.executemany(
                    f"INSERT INTO unit_reference (version_id, position, {_REFERENCE_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        (version.version_id, position, *_reference_row(reference))
                        for position, reference in enumerate(references)
                    ),
                )

    def update(self, version: ActVersion) -> None:
        """Přepíše údaje známého znění, např. platnost ukončenou novelou."""
        with self._transaction() as connection:
            connection.execute(
                f"UPDATE version SET ({_VERSION_COLUMNS}) = (?, ?, ?, ?, ?, ?, ?) "
                "WHERE version_id = ?",
                (*astuple(version), version.version_id),
            )

    def remove(self, version_id: str) -> None:
        """Zapomene znění; akt, kterému tím nezůstane žádné znění, zapomene také."""
        with self._transaction() as connection:
            _delete_version_details(connection, version_id)
            connection.execute("DELETE FROM version WHERE version_id = ?", (version_id,))
            connection.execute(
                "DELETE FROM act WHERE NOT EXISTS "
                "(SELECT 1 FROM version WHERE version.act_id = act.act_id)"
            )

    def replace_aliases(self, aliases: Mapping[str, Sequence[str]]) -> None:
        """Nahradí všechny aliasy aktů danými."""
        with self._transaction() as connection:
            connection.execute("DELETE FROM alias")
            connection.executemany(
                "INSERT INTO alias (act_id, position, alias) VALUES (?, ?, ?)",
                (
                    (act_id, position, alias)
                    for act_id, names in aliases.items()
                    for position, alias in enumerate(names)
                ),
            )

    def aliases(self) -> dict[str, list[str]]:
        """Aliasy po aktech, v pořadí, v jakém byly zapsány."""
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT act_id, alias FROM alias ORDER BY act_id, position"
            ).fetchall()
        by_act: dict[str, list[str]] = {}
        for act_id, alias in rows:
            by_act.setdefault(act_id, []).append(alias)
        return by_act

    def replace_act_catalog(self, catalog: ActCatalog) -> None:
        """Nahradí katalog aktů, novel a změn jednotek zdroje; katalogy jiných zdrojů zůstanou.

        Novela i změna jednotky patří zdroji, jehož katalog vede měnící nebo měněný
        akt: zdroje si akty navzájem nemění a měnící akt katalog vede vždy, i když
        měněný chybí.
        """
        source = (catalog.source_system,)
        with self._transaction() as connection:
            connection.execute(
                f"DELETE FROM amendment WHERE amending_act_id IN ({_SOURCE_CATALOG}) "
                f"OR amended_act_id IN ({_SOURCE_CATALOG})",
                source * 2,
            )
            connection.execute(
                f"DELETE FROM unit_change WHERE amending_act_id IN ({_SOURCE_CATALOG}) "
                f"OR act_id IN ({_SOURCE_CATALOG})",
                source * 2,
            )
            for table in ("act_correction", "application_day"):
                connection.execute(
                    f"DELETE FROM {table} WHERE act_id IN ({_SOURCE_CATALOG})", source
                )
            connection.execute("DELETE FROM catalog_act WHERE source_system = ?", source)
            connection.executemany(
                f"INSERT INTO catalog_act ({_ACT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (astuple(act) for act in catalog.acts),
            )
            connection.executemany(
                f"INSERT INTO amendment ({_AMENDMENT_COLUMNS}) VALUES (?, ?, ?)",
                (astuple(amendment) for amendment in catalog.amendments),
            )
            connection.executemany(
                "UPDATE catalog_act SET repealed_on = ? WHERE act_id = ?",
                ((repeal.repealed_on, repeal.act_id) for repeal in catalog.repeals),
            )
            connection.executemany(
                f"INSERT INTO unit_change ({_UNIT_CHANGE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)",
                (astuple(change) for change in catalog.unit_changes),
            )
            connection.executemany(
                f"INSERT INTO act_correction ({_CORRECTION_COLUMNS}) VALUES (?, ?, ?, ?)",
                (astuple(correction) for correction in catalog.corrections),
            )
            connection.executemany(
                f"INSERT INTO application_day ({_APPLICATION_DAY_COLUMNS}) VALUES (?, ?, ?, ?)",
                (astuple(day) for day in catalog.application_days),
            )

    def corrections(self, act_id: str) -> list[Correction]:
        """Opravy textu aktu od nejstarší; databáze starší revize je nezná."""
        with self._transaction() as connection:
            if revision(connection) < APPLICATION_REVISION:
                return []
            rows = connection.execute(
                f"SELECT {_CORRECTION_COLUMNS} FROM act_correction WHERE act_id = ? "
                "ORDER BY published_on, source_key",
                (act_id,),
            ).fetchall()
        return [Correction(*row) for row in rows]

    def application_days(self, act_id: str) -> list[ApplicationDay]:
        """Dny použitelnosti aktu a jeho částí podle dne; databáze starší revize je nezná."""
        with self._transaction() as connection:
            if revision(connection) < APPLICATION_REVISION:
                return []
            rows = connection.execute(
                f"SELECT {_APPLICATION_DAY_COLUMNS} FROM application_day WHERE act_id = ? "
                "ORDER BY day, kind, provision",
                (act_id,),
            ).fetchall()
        return [
            ApplicationDay(act_id, day, ApplicationKind(kind), provision)
            for act_id, day, kind, provision in rows
        ]

    def catalog_acts(self) -> list[Act]:
        """Všechny akty katalogu; bez katalogu žádné."""
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_ACT_COLUMNS} FROM catalog_act ORDER BY act_id"
            ).fetchall()
        return [Act(*row) for row in rows]

    def repeal_days(self) -> dict[str, str]:
        """Den zrušení každého zrušeného aktu katalogu; databáze starší revize je nezná."""
        with self._transaction() as connection:
            if revision(connection) < REPEAL_REVISION:
                return {}
            rows = connection.execute(
                "SELECT act_id, repealed_on FROM catalog_act WHERE repealed_on IS NOT NULL"
            ).fetchall()
        return {act_id: repealed_on for act_id, repealed_on in rows}

    def unit_changes(self, act_id: str, unit: str, number: str) -> list[UnitChange]:
        """Změny jedné jednotky aktu od nejnovější; databáze starší revize je nezná."""
        return self._unit_changes(
            "act_id = ? AND unit = ? AND number = ? ORDER BY effective_from DESC, amending_act_id",
            (act_id, unit, number),
        )

    def unit_changes_between(self, act_id: str, after: str, until: str) -> list[UnitChange]:
        """Změny jednotek aktu účinné po dni `after` a nejpozději dnem `until`."""
        return self._unit_changes(
            "act_id = ? AND effective_from > ? AND effective_from <= ? "
            "ORDER BY effective_from, unit, number, amending_act_id",
            (act_id, after, until),
        )

    def _unit_changes(self, condition: str, values: tuple[str, ...]) -> list[UnitChange]:
        with self._transaction() as connection:
            if revision(connection) < UNIT_HISTORY_REVISION:
                return []
            rows = connection.execute(
                f"SELECT {_UNIT_CHANGE_COLUMNS} FROM unit_change WHERE {condition}", values
            ).fetchall()
        return [_unit_change(row) for row in rows]

    def references_from(self, version_id: str, unit: str, number: str) -> list[Reference]:
        """Odkazy jednotky znění v pořadí, v jakém je znění uvádí."""
        with self._transaction() as connection:
            if revision(connection) < REFERENCE_REVISION:
                return []
            rows = connection.execute(
                f"SELECT {_REFERENCE_COLUMNS} FROM unit_reference "
                "WHERE version_id = ? AND unit = ? AND number = ? ORDER BY position",
                (version_id, unit, number),
            ).fetchall()
        return [_reference(row) for row in rows]

    def references_to(
        self, act_id: str, unit: str | None, number: str | None
    ) -> list[VersionReference]:
        """Odkazy všech znění na jednotku aktu; bez jednotky na akt jako celek."""
        with self._transaction() as connection:
            if revision(connection) < REFERENCE_REVISION:
                return []
            rows = connection.execute(
                f"SELECT version_id, {_REFERENCE_COLUMNS} FROM unit_reference "
                "WHERE target_act_id = ? AND target_unit IS ? AND target_number IS ? "
                "ORDER BY version_id, position",
                (act_id, unit, number),
            ).fetchall()
        return [VersionReference(version_id, _reference(rest)) for version_id, *rest in rows]

    def amendments_of(self, act_id: str) -> list[Amendment]:
        """Novely, které akt změnily, podle dne účinnosti."""
        return self._amendments("amended_act_id = ?", act_id)

    def amendments_by(self, act_id: str) -> list[Amendment]:
        """Změny, které akt jako novela provedl, podle dne účinnosti."""
        return self._amendments("amending_act_id = ?", act_id)

    def _amendments(self, condition: str, act_id: str) -> list[Amendment]:
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_AMENDMENT_COLUMNS} FROM amendment WHERE {condition} "
                "ORDER BY effective_from, amended_act_id, amending_act_id",
                (act_id,),
            ).fetchall()
        return [Amendment(*row) for row in rows]

    def acts(self) -> list[Act]:
        with self._transaction() as connection:
            rows = connection.execute(f"SELECT {_ACT_COLUMNS} FROM act ORDER BY act_id").fetchall()
        return [Act(*row) for row in rows]

    def versions(self, act_id: str) -> list[ActVersion]:
        """Známá znění aktu od nejstaršího."""
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_VERSION_COLUMNS} FROM version WHERE act_id = ? ORDER BY valid_from",
                (act_id,),
            ).fetchall()
        return [_version(row) for row in rows]

    def outline(self, version_id: str) -> list[OutlineEntry]:
        """Členění znění v pořadí dokumentu; znění bez členění nebo neznámé má prázdné."""
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_DIVISION_COLUMNS} FROM division WHERE version_id = ? ORDER BY position",
                (version_id,),
            ).fetchall()
        return [_outline_entry(row) for row in rows]

    def versions_from(self, source_system: str) -> list[ActVersion]:
        """Známá znění aktů z daného zdroje, po aktech od nejstaršího."""
        columns = ", ".join(f"version.{column}" for column in _VERSION_COLUMNS.split(", "))
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {columns} FROM version JOIN act USING (act_id) "
                "WHERE act.source_system = ? ORDER BY act_id, valid_from",
                (source_system,),
            ).fetchall()
        return [_version(row) for row in rows]

    def versions_starting_between(self, after: str, until: str) -> list[ActVersion]:
        """Znění, jejichž účinnost začíná po dni `after` a nejpozději dnem `until` (ISO data)."""
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_VERSION_COLUMNS} FROM version "
                "WHERE valid_from > ? AND valid_from <= ? ORDER BY valid_from, act_id",
                (after, until),
            ).fetchall()
        return [_version(row) for row in rows]

    def versions_effective_on(self, day: str) -> list[ActVersion]:
        """Znění všech aktů, jejichž účinnost zahrnuje den (ISO datum), po aktech."""
        with self._transaction() as connection:
            rows = connection.execute(
                f"SELECT {_VERSION_COLUMNS} FROM version "
                "WHERE valid_from <= ? AND (valid_to IS NULL OR valid_to >= ?) "
                "ORDER BY act_id, valid_from",
                (day, day),
            ).fetchall()
        return [_version(row) for row in rows]

    def version_count(self) -> int:
        with self._transaction() as connection:
            (count,) = connection.execute("SELECT COUNT(*) FROM version").fetchone()
        return int(count)

    def data_dates(self) -> dict[str, str]:
        """Den, ke kterému jsou data zdroje jistě aktuální (nejstarší stažení znění), po zdrojích."""
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT act.source_system, MIN(version.retrieved_on) FROM version "
                "JOIN act ON act.act_id = version.act_id "
                "GROUP BY act.source_system ORDER BY act.source_system"
            ).fetchall()
        return {source_system: oldest for source_system, oldest in rows}

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """Transakce nad daty, s kontrolou cizích klíčů."""
        with self._open(_FOREIGN_KEYS_ON) as connection:
            yield connection

    @contextmanager
    def _schema_change(self) -> Iterator[sqlite3.Connection]:
        """Transakce, která mění schéma; cizí klíče jsou vypnuté, jak to SQLite pro změny
        schématu doporučuje, takže tabulky jde mazat a přestavovat v libovolném pořadí."""
        with self._open(_FOREIGN_KEYS_OFF) as connection:
            yield connection

    @contextmanager
    def _open(self, foreign_keys_pragma: str) -> Iterator[sqlite3.Connection]:
        # Cizí klíče jde přepnout jen mimo transakci, proto se autocommit vypíná až potom.
        connection = sqlite3.connect(self._path, autocommit=True)
        try:
            connection.execute(foreign_keys_pragma)
            connection.autocommit = False
            with connection:
                yield connection
        finally:
            connection.close()


def _drop_tables(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for (name,) in rows:
        connection.execute(f'DROP TABLE "{name}"')


def _has_table(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _delete_version_details(connection: sqlite3.Connection, version_id: str) -> None:
    connection.execute("DELETE FROM division WHERE version_id = ?", (version_id,))
    if revision(connection) >= REFERENCE_REVISION:
        connection.execute("DELETE FROM unit_reference WHERE version_id = ?", (version_id,))


def _division_row(entry: OutlineEntry) -> tuple[str, str, str, int, str, str, int]:
    division = entry.division
    return (
        division.path,
        division.label,
        division.heading,
        entry.depth,
        entry.first_unit,
        entry.last_unit,
        entry.unit_count,
    )


def _outline_entry(row: tuple[str, str, str, int, str, str, int]) -> OutlineEntry:
    path, label, heading, depth, first_unit, last_unit, unit_count = row
    return OutlineEntry(
        division=Division(path=path, label=label, heading=heading),
        depth=depth,
        first_unit=first_unit,
        last_unit=last_unit,
        unit_count=unit_count,
    )


def _reference_row(reference: Reference) -> tuple[str | None, ...]:
    return (
        reference.unit,
        reference.number,
        reference.target_act_id,
        reference.target_unit,
        reference.target_number,
        reference.kind,
        reference.citation,
    )


def _reference(row: tuple[str, str, str, str | None, str | None, str, str]) -> Reference:
    unit, number, target_act_id, target_unit, target_number, kind, citation = row
    return Reference(
        unit=UnitKind(unit),
        number=number,
        target_act_id=target_act_id,
        target_unit=UnitKind(target_unit) if target_unit is not None else None,
        target_number=target_number,
        kind=ReferenceKind(kind),
        citation=citation,
    )


def _unit_change(row: tuple[str, str, str, str, str, str]) -> UnitChange:
    act_id, unit, number, effective_from, amending_act_id, kind = row
    return UnitChange(
        act_id, UnitKind(unit), number, effective_from, amending_act_id, UnitChangeKind(kind)
    )


def _version(row: tuple[str, str, str, str | None, int, str, str]) -> ActVersion:
    version_id, act_id, valid_from, valid_to, is_promulgated, source_iri, retrieved_on = row
    return ActVersion(
        version_id=version_id,
        act_id=act_id,
        valid_from=valid_from,
        valid_to=valid_to,
        is_promulgated=bool(is_promulgated),
        source_iri=source_iri,
        retrieved_on=retrieved_on,
    )
