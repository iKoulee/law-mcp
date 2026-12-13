"""Tabulka chunků v LanceDB: řádky znění, jejich otisky a uložené vektory.

Indexer přes ni zjišťuje, co z jeho vstupu už v databázi je, a přepisuje
znění, která se změnila. Řádky jednoho znění se mění vždy všechny naráz.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from typing import Any, Protocol

# Počet řádků v jednom zápisu do LanceDB
STORE_BATCH_SIZE = 500

# Počet otisků v jednom dotazu na uložené vektory, aby filtr nebyl neúnosně dlouhý
LOOKUP_BATCH_SIZE = 500

# ANN index nad vektory. Skalární kvantizace drží každou složku vektoru v jednom bajtu,
# takže pořadí kandidátů skoro nezkreslí; produktová (IVF_PQ, 64 podvektorů) ho na
# vektorech bge-m3 zkreslila tak, že z přesných prvních 20 chunků našla třetinu až dvě
# třetiny (měřeno 7. 12. 2026, viz docs/esbirka-integration.md, Způsoby hledání).
VECTOR_INDEX_TYPE = "IVF_SQ"
VECTOR_METRIC = "cosine"

# LanceDB maže verze starší než dané stáří, počítané podle jejích hodin ve chvíli, kdy
# mazání začne, tedy o něco později, než se stáří spočítalo. O tolik starší verze
# navíc zůstanou, aby nezmizela ta, kterou může číst dotaz.
CLOCK_MARGIN = timedelta(seconds=1)

# Slučování souborů je v LanceDB spojené s úklidem verzí (výchozí: starší sedmi dní);
# stáří, kterého žádná verze nedosáhne, ho vypne.
KEEP_EVERY_VERSION = timedelta(days=365 * 100)

# Sloupec s termy embed textu, nad kterým stojí fulltextový index
SEARCH_TEXT_COLUMN = "search_text"
VECTOR_COLUMN = "vector"

type Row = Mapping[str, Any]

# Sloupce řádku, které se ukazují čtenáři: všechny kromě vektoru a embed textu.
DISPLAY_COLUMNS = [
    "id",
    "act_id",
    "version_id",
    "act_citation",
    "unit",
    "number",
    "label",
    "part",
    "part_count",
    "ordinal",
    "heading",
    "group_heading",
    "breadcrumb",
    "text",
    "footnotes",
    "eli",
    "valid_from",
    "valid_to",
]
_PART_COLUMNS = ["label", "unit", "number", "part", "content_hash"]


@dataclass(frozen=True)
class RowFingerprint:
    """Údaje řádku, podle kterých se pozná, že se nezměnil.

    Otisk obsahu pokrývá celý embed text (hierarchii, nadpisy, označení, text
    a poznámky), takže textové sloupce tu nejsou. Ostatní krátké sloupce tu jsou
    všechny, aby se řádek přepsal i tehdy, když se změní jen způsob, jak je
    indexer nebo chunker odvozuje.
    """

    content_hash: str
    ordinal: int
    act_id: str
    act_citation: str
    unit: str
    number: str
    label: str
    part: int
    part_count: int
    eli: str
    source: str
    char_count: int
    valid_from: str
    valid_to: str | None

    @classmethod
    def of(cls, row: Row) -> RowFingerprint:
        return cls(**{name: row[name] for name in _FINGERPRINT_FIELDS})


_FINGERPRINT_FIELDS = [field.name for field in fields(RowFingerprint)]

type VersionFingerprint = dict[str, RowFingerprint]  # id chunku → otisk řádku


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
        for row in self._select(["id", "version_id", *_FINGERPRINT_FIELDS]):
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

    def unit_rows(self, version_id: str, unit: str, number: str) -> list[dict[str, Any]]:
        """Všechny části jednotky znění v pořadí dokumentu; víc jednotek téhož čísla za sebou."""
        where = (
            f"version_id = {sql_string(version_id)} AND unit = {sql_string(unit)} "
            f"AND number = {sql_string(number)}"
        )
        return _in_document_order(self._select([*DISPLAY_COLUMNS], where))

    def version_parts(self, version_id: str) -> list[dict[str, Any]]:
        """Označení, druh a číslo jednotky, pořadí části a otisk obsahu chunků znění v pořadí."""
        rows = _in_document_order(
            self._select([*_PART_COLUMNS, "ordinal"], f"version_id = {sql_string(version_id)}")
        )
        return [{column: row[column] for column in _PART_COLUMNS} for row in rows]

    def compact(self) -> None:
        """Sloučí soubory, které po sobě nechaly zápisy jednotlivých znění.

        Každé přepsané znění přidá do tabulky malý fragment; tisíce fragmentů
        zpomalí dotazy indexeru i serveru o řád. Žádnou verzi tabulky nesmaže: o tom
        rozhoduje `remove_versions_superseded_before`, které ví, co může dotaz číst.
        """
        self._table.optimize(cleanup_older_than=KEEP_EVERY_VERSION)

    def remove_versions_superseded_before(self, moment: datetime) -> None:
        """Smaže verze tabulky, které přestaly být poslední před `moment`; poslední zůstane.

        Server čte vždy poslední verzi, ale dotaz, který začal před zápisem, dočítá
        verzi, kterou zápis vystřídal; kdyby její soubory zmizely, selže. Proto zůstane
        i verze, která byla poslední v `moment`. `moment` je místní čas bez časového
        pásma, jak LanceDB verze označuje.
        """
        self._table.optimize(cleanup_older_than=self._age_of_version_in_use(moment))

    def _age_of_version_in_use(self, moment: datetime) -> timedelta:
        """Stáří nejstarší verze, kterou může číst dotaz začatý v `moment` nebo později."""
        created: list[datetime] = sorted(
            listed["timestamp"] for listed in self._table.list_versions()
        )
        in_use = max(
            (timestamp for timestamp in created if timestamp <= moment), default=created[0]
        )
        if in_use == created[-1]:
            return timedelta(0)
        return datetime.now() - in_use + CLOCK_MARGIN

    def build_fulltext_index(self) -> None:
        """Postaví fulltextový index znovu, nad termy všech řádků.

        Termy už analyzoval `fulltext_analysis`, LanceDB je jen dělí mezerou: její
        tokenizéry češtinu neskloňují.
        """
        self._table.create_fts_index(
            SEARCH_TEXT_COLUMN,
            replace=True,
            base_tokenizer="whitespace",
            lower_case=False,
            stem=False,
            remove_stop_words=False,
            ascii_folding=False,
        )

    def build_vector_index(self) -> None:
        """Postaví ANN index nad vektory znovu; počet oddílů zvolí LanceDB podle počtu řádků.

        Metrika musí být stejná jako při hledání: s jinou by LanceDB index nepoužila.
        """
        self._table.create_index(
            metric=VECTOR_METRIC, vector_column_name=VECTOR_COLUMN, index_type=VECTOR_INDEX_TYPE
        )

    def vector_index_type(self) -> str | None:
        """Druh ANN indexu nad vektory („IvfSq“), nebo None: hledání pak porovná všechny řádky."""
        for index in self._table.list_indices():
            if index.columns == [VECTOR_COLUMN]:
                return str(index.index_type)
        return None

    def _select(self, columns: list[str], where: str | None = None) -> list[dict[str, Any]]:
        query = self._table.search()
        if where is not None:
            query = query.where(where)
        rows: list[dict[str, Any]] = (
            query.select(columns).limit(max(self.count_rows(), 1)).to_list()
        )
        return rows


def _in_document_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: row["ordinal"])


def sql_string(value: str) -> str:
    """Řetězec jako literál SQL filtru LanceDB; apostrof se zdvojí."""
    escaped = value.replace("'", "''")
    return f"'{escaped}'"
