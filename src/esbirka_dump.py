"""
Proudové čtení hromadných dumpů otevřených dat e-Sbírky.

Dump je jeden objekt JSON s polem `položky`, ve kterém je každá položka
jedním záznamem datové sady. Dumpy mají rozbalené jednotky až desítky GB,
proto se čtou po blocích a položky se vydávají jedna po druhé.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TextIO

type DumpItem = dict[str, Any]

READ_SIZE = 1 << 20  # znaků na jedno čtení
ITEMS_START = re.compile(r'"položky"\s*:\s*\[')
ITEM_SEPARATORS = re.compile(r"[\s,]*")
ITEMS_END = "]"


class DumpFormatError(ValueError):
    """Text dumpu neodpovídá očekávanému tvaru."""


class _Buffer:
    """Načtený a dosud nezpracovaný text dumpu."""

    def __init__(self, stream: TextIO, read_size: int) -> None:
        self._stream = stream
        self._read_size = read_size
        self.text = ""
        self.position = 0

    def read_more(self) -> None:
        """Zahodí zpracovaný text a přidá další blok; na konci dumpu vyhodí chybu."""
        more = self._stream.read(self._read_size)
        if not more:
            raise DumpFormatError("Dump skončil uprostřed pole položek.")
        self.text = self.text[self.position :] + more
        self.position = 0

    def skip_separators(self) -> None:
        self.position = _match_end(ITEM_SEPARATORS, self.text, self.position)

    @property
    def exhausted(self) -> bool:
        return self.position >= len(self.text)


def open_dump(path: Path) -> TextIO:
    """Otevře dump stažený z e-Sbírky (JSON komprimovaný gzipem) jako text."""
    return gzip.open(path, "rt", encoding="utf-8")


def iter_dump_items(stream: TextIO, read_size: int = READ_SIZE) -> Iterator[DumpItem]:
    """Projde položky dumpu jednu po druhé, aniž by načetl celý soubor."""
    buffer = _Buffer(stream, read_size)
    _skip_to_items(buffer)
    decoder = json.JSONDecoder()
    while True:
        buffer.skip_separators()
        if buffer.exhausted:
            buffer.read_more()
            continue
        if buffer.text.startswith(ITEMS_END, buffer.position):
            return
        try:
            item, buffer.position = decoder.raw_decode(buffer.text, buffer.position)
        except json.JSONDecodeError:
            buffer.read_more()
            continue
        yield item


def _skip_to_items(buffer: _Buffer) -> None:
    while (start := ITEMS_START.search(buffer.text)) is None:
        buffer.read_more()
    buffer.position = start.end()


def _match_end(pattern: re.Pattern[str], text: str, position: int) -> int:
    match = pattern.match(text, position)
    return match.end() if match else position
