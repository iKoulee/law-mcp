"""Tabulka chunků v LanceDB: řádky znění, jejich otisky a uložené vektory.

Indexer přes ni zjišťuje, co z jeho vstupu už v databázi je, a přepisuje
znění, která se změnila. Řádky jednoho znění se mění vždy všechny naráz.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

# Počet řádků v jednom zápisu do LanceDB
STORE_BATCH_SIZE = 500

# Počet otisků v jednom dotazu na uložené vektory, aby filtr nebyl neúnosně dlouhý
LOOKUP_BATCH_SIZE = 500

type Row = Mapping[str, Any]


@dataclass(frozen=True)
class RowFingerprint:
    """Údaje řádku, podle kterých se pozná, že se nezměnil.

    Otisk obsahu pokrývá celý embed text (hierarchii, nadpisy, označení, text
    a poznámky). Ostatní sloupce řádku jsou z něj, z `id` a ze znění odvozené,
    kromě pořadí ve znění, citace aktu a platnosti znění; ty jsou tu zvlášť.
    """

    content_hash: str
    ordinal: int
    act_citation: str
    valid_from: str
    valid_to: str | None

    @classmethod
    def of(cls, row: Row) -> RowFingerprint:
        return cls(
            content_hash=row["content_hash"],
            ordinal=row["ordinal"],
            act_citation=row["act_citation"],
            valid_from=row["valid_from"],
            valid_to=row["valid_to"],
        )


type VersionFingerprint = dict[str, RowFingerprint]  # id chunku → otisk řádku

_FINGERPRINT_COLUMNS = ["id", "version_id", "content_hash", "ordinal", "act_citation"]
_VALIDITY_COLUMNS = ["valid_from", "valid_to"]


class VersionRowWriter(Protocol):
    """Co potřebuje ten, kdo přepisuje řádky změněných znění."""

    def vectors(self, content_hashes: Collection[str]) -> dict[str, list[float]]: ...

    def replace_version(self, version_id: str, rows: Sequence[Row]) -> None: ...


class VersionRowHistory(Protocol):
    """Co potřebuje ten, kdo řádkům znění mimo vstup mění platnost nebo je maže."""

    def set_validity(self, version_id: str, valid_from: str, valid_to: str | None) -> None: ...

    def remove_version(self, version_id: str) -> None: ...


class ChunkTable:
    """Řádky chunků v tabulce LanceDB."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def count_rows(self) -> int:
        count: int = self._table.count_rows()
        return count

    def fingerprints(self) -> dict[str, VersionFingerprint]:
        """Otisky všech řádků po zněních."""
        by_version: dict[str, VersionFingerprint] = defaultdict(dict)
        for row in self._select([*_FINGERPRINT_COLUMNS, *_VALIDITY_COLUMNS]):
            by_version[row["version_id"]][row["id"]] = RowFingerprint.of(row)
        return dict(by_version)

    def vectors(self, content_hashes: Collection[str]) -> dict[str, list[float]]:
        """Uložené vektory k daným otiskům obsahu; otisky, které tabulka nezná, chybí."""
        hashes = sorted(content_hashes)
        found: dict[str, list[float]] = {}
        for start in range(0, len(hashes), LOOKUP_BATCH_SIZE):
            batch = hashes[start : start + LOOKUP_BATCH_SIZE]
            where = f"content_hash IN ({', '.join(sql_string(value) for value in batch)})"
            for row in self._select(["content_hash", "vector"], where):
                found[row["content_hash"]] = list(row["vector"])
        return found

    def replace_version(self, version_id: str, rows: Sequence[Row]) -> None:
        """Nahradí všechny řádky znění danými řádky."""
        self.remove_version(version_id)
        for start in range(0, len(rows), STORE_BATCH_SIZE):
            self._table.add(list(rows[start : start + STORE_BATCH_SIZE]))

    def set_validity(self, version_id: str, valid_from: str, valid_to: str | None) -> None:
        """Přepíše platnost všem řádkům znění."""
        self._table.update(
            where=f"version_id = {sql_string(version_id)}",
            values={"valid_from": valid_from, "valid_to": valid_to},
        )

    def remove_version(self, version_id: str) -> None:
        self._table.delete(f"version_id = {sql_string(version_id)}")

    def compact(self) -> None:
        """Sloučí soubory, které po sobě nechaly zápisy jednotlivých znění.

        Každé přepsané znění přidá do tabulky malý fragment; tisíce fragmentů
        zpomalí dotazy indexeru i serveru o řád.
        """
        self._table.optimize()

    def _select(self, columns: list[str], where: str | None = None) -> list[dict[str, Any]]:
        query = self._table.search()
        if where is not None:
            query = query.where(where)
        rows: list[dict[str, Any]] = (
            query.select(columns).limit(max(self.count_rows(), 1)).to_list()
        )
        return rows


def sql_string(value: str) -> str:
    """Řetězec jako literál SQL filtru LanceDB; apostrof se zdvojí."""
    escaped = value.replace("'", "''")
    return f"'{escaped}'"
