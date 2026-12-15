"""Revize metadat: aditivní změny `metadata.sqlite`, které nevyžadují přestavět tabulku chunků.

`SCHEMA_VERSION` hlídá to, co se bez přepočtu vektorů změnit nedá. Nové tabulky
a sloupce metadat přibývají kroky migrace; číslo revize je počet provedených
kroků a SQLite ho drží v hlavičce souboru (`PRAGMA user_version`), takže
databáze, která vznikla před zavedením revizí, je v revizi 0.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence

type Migration = Callable[[sqlite3.Connection], None]
"""Krok migrace: změna schématu metadat, která zvýší revizi o jednu."""


def _add_repeal_day(connection: sqlite3.Connection) -> None:
    """Revize 1: den zrušení aktu katalogu (fáze 10, krok 10.3)."""
    connection.execute("ALTER TABLE catalog_act ADD COLUMN repealed_on TEXT")


def _add_unit_changes(connection: sqlite3.Connection) -> None:
    """Revize 2: změny jednotek aktů katalogu, historie ustanovení (fáze 10, krok 10.4)."""
    connection.execute(
        """
        CREATE TABLE unit_change (
            act_id          TEXT NOT NULL,
            unit            TEXT NOT NULL,
            number          TEXT NOT NULL,
            effective_from  TEXT NOT NULL,
            amending_act_id TEXT NOT NULL,
            kind            TEXT NOT NULL,
            PRIMARY KEY (act_id, unit, number, effective_from, amending_act_id)
        ) STRICT, WITHOUT ROWID
        """
    )
    connection.execute("CREATE INDEX unit_change_by ON unit_change (amending_act_id)")


def _add_unit_references(connection: sqlite3.Connection) -> None:
    """Revize 3: odkazy jednotek znění na jednotky a akty (fáze 10, krok 10.5)."""
    connection.execute(
        """
        CREATE TABLE unit_reference (
            version_id    TEXT    NOT NULL REFERENCES version (version_id),
            position      INTEGER NOT NULL,
            unit          TEXT    NOT NULL,
            number        TEXT    NOT NULL,
            target_act_id TEXT    NOT NULL,
            target_unit   TEXT,
            target_number TEXT,
            kind          TEXT    NOT NULL,
            citation      TEXT    NOT NULL,
            PRIMARY KEY (version_id, position)
        ) STRICT, WITHOUT ROWID
        """
    )
    connection.execute(
        "CREATE INDEX unit_reference_target "
        "ON unit_reference (target_act_id, target_unit, target_number)"
    )


def _add_corrections_and_application_days(connection: sqlite3.Connection) -> None:
    """Revize 4: opravy textu aktů a dny jejich použitelnosti (fáze 10, krok 10.7)."""
    connection.execute(
        """
        CREATE TABLE act_correction (
            act_id       TEXT NOT NULL,
            published_on TEXT NOT NULL,
            source_key   TEXT NOT NULL,
            source_iri   TEXT NOT NULL,
            PRIMARY KEY (act_id, source_key)
        ) STRICT, WITHOUT ROWID
        """
    )
    connection.execute(
        """
        CREATE TABLE application_day (
            act_id    TEXT NOT NULL,
            day       TEXT NOT NULL,
            kind      TEXT NOT NULL,
            provision TEXT NOT NULL,
            PRIMARY KEY (act_id, day, kind, provision)
        ) STRICT, WITHOUT ROWID
        """
    )


MIGRATIONS: tuple[Migration, ...] = (
    _add_repeal_day,
    _add_unit_changes,
    _add_unit_references,
    _add_corrections_and_application_days,
)
"""Kroky migrace v pořadí revizí; nový krok se jen přidá na konec, žádný se nemění."""

REPEAL_REVISION = 1  # od této revize nese katalog aktů den zrušení
UNIT_HISTORY_REVISION = 2  # od této revize nese katalog aktů změny jednotek
REFERENCE_REVISION = 3  # od této revize nesou znění odkazy svých jednotek
APPLICATION_REVISION = 4  # od této revize nese katalog aktů opravy a dny použitelnosti


class NewerMetadataError(RuntimeError):
    """Metadata zapsal novější kód: zná kroky migrace, které tento kód nezná."""

    def __init__(self, revision: int, known_revision: int) -> None:
        super().__init__(
            f"Metadata databáze jsou v revizi {revision}, tento kód zná nejvýš "
            f"revizi {known_revision}. Databázi zapsala novější verze; aktualizuj kód."
        )
        self.revision = revision
        self.known_revision = known_revision


def revision(connection: sqlite3.Connection) -> int:
    """Revize metadat v databázi spojení."""
    (stored,) = connection.execute("PRAGMA user_version").fetchone()
    return int(stored)


def migrate(connection: sqlite3.Connection, migrations: Sequence[Migration]) -> None:
    """Provede kroky, které databáze spojení ještě nemá, a zapíše novou revizi.

    Revize je pořadí kroku v `migrations` od jedné. Transakci spravuje volající,
    takže se kroky provedou buď všechny, nebo žádný.
    """
    stored = revision(connection)
    if stored > len(migrations):
        raise NewerMetadataError(stored, len(migrations))
    for step in migrations[stored:]:
        step(connection)
    connection.execute(f"PRAGMA user_version = {len(migrations)}")
