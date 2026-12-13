"""Testy revizí metadat: kroky migrace nad skutečným SQLite."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from conftest import create_table_migration
from metadata_migrations import NewerMetadataError, migrate, revision

FIRST = create_table_migration("first")
SECOND = create_table_migration("second")


def tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    return [name for (name,) in rows]


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(tmp_path / "metadata.sqlite", autocommit=False)
    try:
        yield connection
    finally:
        connection.close()


def test_database_without_any_migration_is_in_revision_zero(
    connection: sqlite3.Connection,
) -> None:
    assert revision(connection) == 0


def test_migrate_applies_every_step_and_sets_the_revision(
    connection: sqlite3.Connection,
) -> None:
    migrate(connection, (FIRST, SECOND))

    assert (tables(connection), revision(connection)) == (["first", "second"], 2)


def test_migrate_applies_only_the_steps_after_the_stored_revision(
    connection: sqlite3.Connection,
) -> None:
    migrate(connection, (FIRST,))

    migrate(connection, (FIRST, SECOND))

    assert (tables(connection), revision(connection)) == (["first", "second"], 2)


def test_migrate_refuses_metadata_written_by_newer_code(connection: sqlite3.Connection) -> None:
    migrate(connection, (FIRST, SECOND))

    with pytest.raises(NewerMetadataError, match=r"revizi 2.*revizi 1") as error:
        migrate(connection, (FIRST,))

    assert (error.value.revision, error.value.known_revision) == (2, 1)
