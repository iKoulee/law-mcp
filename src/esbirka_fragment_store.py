"""
Úložiště fragmentů vybraných znění složené z hromadných dumpů.

Dump 003 nese uzly stromů znění, dump 004 texty fragmentů; spojují se přes
`fragment-id`. Dump 004 není seřazený a rozbalený má desítky GB, proto se
uzly i texty vybraných znění ukládají do souboru SQLite a strom znění se
skládá až dotazem. Úložiště je pracovní kopie vstupních dat: jde zahodit
a postavit znovu z dumpů.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from esbirka_fragment_dump import DumpNode, DumpText
from esbirka_fragments import RawFragment, fragment_tree
from esbirka_model import Fragment, Version
from esbirka_version_dump import VersionRecord

# Dumpy jsou úplné, takže prázdné znění není výpadek jako u SPARQL endpointu.
NO_TEXT_HINT = "Hromadné dumpy 003 a 004 k němu text nemají."

_SCHEMA = """
    DROP TABLE IF EXISTS published_version;
    DROP TABLE IF EXISTS fragment;
    DROP TABLE IF EXISTS node;
    DROP TABLE IF EXISTS version;

    CREATE TABLE version (
        document_id INTEGER PRIMARY KEY,
        iri         TEXT    NOT NULL UNIQUE,
        valid_from  TEXT    NOT NULL,
        valid_to    TEXT,
        act         TEXT    NOT NULL,
        citation    TEXT    NOT NULL,
        title       TEXT    NOT NULL
    ) STRICT;

    CREATE TABLE node (
        document_id INTEGER NOT NULL REFERENCES version (document_id),
        iri         TEXT    NOT NULL,
        hierarchy   TEXT    NOT NULL,
        citation    TEXT,
        fragment_id INTEGER NOT NULL
    ) STRICT;
    CREATE INDEX node_document ON node (document_id);
    CREATE INDEX node_fragment ON node (fragment_id);

    CREATE TABLE fragment (
        fragment_id INTEGER PRIMARY KEY,
        kind        TEXT    NOT NULL,
        markup      TEXT
    ) STRICT;

    -- Všechna vyhlášená znění, i ta mimo rozsah: podle nich se v indexu upraví platnost
    -- znění, která z rozsahu vypadla, a smažou znění, která e-Sbírka stáhla.
    CREATE TABLE published_version (
        iri        TEXT PRIMARY KEY,
        valid_from TEXT NOT NULL,
        valid_to   TEXT
    ) STRICT;
"""


_PUBLISHED_TABLE = "published_version"
_VERSION_TABLE = "version"
_TITLE_COLUMN = "title"


class MissingStoreError(LookupError):
    """Úložiště ještě nevzniklo: dumpy do něj nikdo nenačetl."""


@dataclass(frozen=True)
class SelectedVersion:
    """Znění vybrané do rozsahu a akt, ke kterému patří."""

    act: str  # "sb/2012/89"
    citation: str  # "89/2012 Sb."
    title: str  # "Zákon občanský zákoník"
    version: Version


class SqliteFragmentStore:
    """Uzly a texty fragmentů vybraných znění v souboru SQLite."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def reset(self) -> None:
        """Založí prázdné úložiště; dosavadní obsah zahodí."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as connection:
            connection.executescript(_SCHEMA)

    def add_versions(self, records: Iterable[VersionRecord]) -> None:
        """Zapíše vybraná znění; jen jejich uzly pak úložiště přijme."""
        with self._transaction() as connection:
            connection.executemany(
                "INSERT INTO version VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        record.document_id,
                        record.version.iri,
                        record.version.valid_from,
                        record.version.valid_to,
                        record.act,
                        record.citation,
                        record.title,
                    )
                    for record in records
                ),
            )

    def add_published(self, records: Iterable[VersionRecord]) -> None:
        """Zapíše vyhlášená znění, ať jsou v rozsahu, nebo ne.

        Znění, které dump uvádí víckrát, zůstane jednou, s údaji posledního záznamu;
        jediný opakovaný záznam nesmí zastavit import, který úložiště už vyprázdnil.
        """
        with self._transaction() as connection:
            connection.executemany(
                "INSERT OR REPLACE INTO published_version VALUES (?, ?, ?)",
                (
                    (record.version.iri, record.version.valid_from, record.version.valid_to)
                    for record in records
                ),
            )

    def add_nodes(self, nodes: Iterable[DumpNode]) -> int:
        """Uloží uzly vybraných znění; vrátí jejich počet."""
        with self._transaction() as connection:
            cursor = connection.executemany(
                "INSERT INTO node SELECT ?, ?, ?, ?, ? "
                "WHERE EXISTS (SELECT 1 FROM version WHERE document_id = ?)",
                (
                    (
                        node.document_id,
                        node.iri,
                        node.hierarchy,
                        node.citation,
                        node.fragment_id,
                        node.document_id,
                    )
                    for node in nodes
                ),
            )
        return cursor.rowcount

    def add_texts(self, texts: Iterable[DumpText]) -> int:
        """Uloží texty, na které odkazuje některý uložený uzel; vrátí jejich počet."""
        with self._transaction() as connection:
            cursor = connection.executemany(
                "INSERT INTO fragment SELECT ?, ?, ? "
                "WHERE EXISTS (SELECT 1 FROM node WHERE fragment_id = ?)",
                ((text.fragment_id, text.kind, text.markup, text.fragment_id) for text in texts),
            )
        return cursor.rowcount

    def versions(self) -> list[SelectedVersion]:
        """Vybraná znění po aktech, u každého aktu od nejstaršího."""
        self._require_existing()
        with self._transaction() as connection:
            if not _has_column(connection, _VERSION_TABLE, _TITLE_COLUMN):
                raise MissingStoreError(
                    f"Úložiště fragmentů {self._path} vzniklo starší verzí a nemá názvy aktů."
                )
            rows = connection.execute(
                "SELECT act, citation, title, iri, valid_from, valid_to FROM version "
                "ORDER BY act, valid_from"
            ).fetchall()
        return [
            SelectedVersion(
                act=act,
                citation=citation,
                title=title,
                version=Version(iri=iri, valid_from=valid_from, valid_to=valid_to),
            )
            for act, citation, title, iri, valid_from, valid_to in rows
        ]

    def published(self) -> list[Version]:
        """Vyhlášená znění seřazená podle IRI."""
        self._require_existing()
        with self._transaction() as connection:
            if not _has_table(connection, _PUBLISHED_TABLE):
                raise MissingStoreError(
                    f"Úložiště fragmentů {self._path} vzniklo starší verzí a nemá vyhlášená znění."
                )
            rows = connection.execute(
                "SELECT iri, valid_from, valid_to FROM published_version ORDER BY iri"
            ).fetchall()
        return [
            Version(iri=iri, valid_from=valid_from, valid_to=valid_to)
            for iri, valid_from, valid_to in rows
        ]

    def fragments(self, version: Version) -> list[Fragment]:
        """Celý strom fragmentů znění, seřazený v pořadí dokumentu."""
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT node.iri, node.hierarchy, fragment.kind, node.fragment_id, "
                "node.citation, fragment.markup "
                "FROM version JOIN node USING (document_id) JOIN fragment USING (fragment_id) "
                "WHERE version.iri = ?",
                (version.iri,),
            ).fetchall()
        return fragment_tree(version, [RawFragment(*row) for row in rows], NO_TEXT_HINT)

    def _require_existing(self) -> None:
        # SQLite by chybějící soubor potichu založil prázdný.
        if not self._path.exists():
            raise MissingStoreError(f"Úložiště fragmentů {self._path} neexistuje.")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path, autocommit=False)
        try:
            with connection:
                yield connection
        finally:
            connection.close()


def _has_table(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _has_column(connection: sqlite3.Connection, table: str, column: str) -> bool:
    rows = connection.execute("SELECT name FROM pragma_table_info(?)", (table,)).fetchall()
    return (column,) in rows
