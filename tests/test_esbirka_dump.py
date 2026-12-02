"""Testy proudového čtení hromadných dumpů e-Sbírky."""

from __future__ import annotations

import gzip
import io
from pathlib import Path

import pytest

from conftest import DUMP_FIXTURES
from esbirka_dump import DumpFormatError, iter_dump_items, open_dump


def test_iter_dump_items_yields_every_item_of_the_dump() -> None:
    with (DUMP_FIXTURES / "versions_excerpt.json").open(encoding="utf-8") as stream:
        items = list(iter_dump_items(stream))

    assert len(items) == 13
    assert items[0]["iri"] == "esel-esb:eli/cz/sb/1919/621/1919-11-28"


class EndlessDump(io.StringIO):
    """Dump, jehož konec nikdy nepřijde: po úvodním textu selže každé další čtení."""

    def read(self, size: int | None = -1, /) -> str:
        text = super().read(size)
        if not text:
            raise AssertionError("Čtečka chtěla celý dump najednou.")
        return text


def test_iter_dump_items_yields_an_item_before_the_dump_is_read_to_the_end() -> None:
    stream = EndlessDump('{\n\n"položky":[\n{"iri": "a"},\n{"iri": "b"}')

    first = next(iter_dump_items(stream, read_size=8))

    assert first == {"iri": "a"}


def test_iter_dump_items_skips_the_keys_before_the_items() -> None:
    stream = io.StringIO('{"@context": ["x"], "název": "Číselník", "položky": [{"kód": "sb"}]}')

    assert list(iter_dump_items(stream)) == [{"kód": "sb"}]


def test_iter_dump_items_of_a_dump_cut_off_inside_an_item_raises() -> None:
    stream = io.StringIO('{"položky": [{"iri": "a"}, {"iri": ')

    with pytest.raises(DumpFormatError):
        list(iter_dump_items(stream))


def test_iter_dump_items_of_a_text_without_items_raises() -> None:
    stream = io.StringIO('{"chyba": "Služba není dostupná"}')

    with pytest.raises(DumpFormatError):
        list(iter_dump_items(stream))


def test_open_dump_unpacks_a_gzipped_dump(tmp_path: Path) -> None:
    dump = tmp_path / "012CiselnikSbirka.json.gz"
    dump.write_bytes(gzip.compress('{"položky": [{"kód": "sb"}]}'.encode()))

    with open_dump(dump) as stream:
        assert list(iter_dump_items(stream)) == [{"kód": "sb"}]
