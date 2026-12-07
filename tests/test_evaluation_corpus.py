"""Testy korpusu pro vyhodnocení modelů: adresář se soubory chunků a jeho popisem."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from chunk_file import ChunkFile, write_chunk_file
from conftest import CORPUS_OZ_FILE, OZ_ACT, OZ_ACT_VERSION, corpus_chunk, write_corpus
from evaluation_corpus import CorpusError, CorpusFile, Document, read_corpus
from law_model import UnitKind, UnitRef

LEASE = corpus_chunk("2235", "Nájemní smlouvou se pronajímatel zavazuje přenechat byt.")
PURCHASE = corpus_chunk("2079", "Kupní smlouvou se prodávající zavazuje odevzdat věc.")


def test_document_carries_the_unit_and_the_embed_text_of_its_chunk(tmp_path: Path) -> None:
    corpus = read_corpus(write_corpus(tmp_path, [LEASE]))

    assert corpus.documents == (
        Document(
            chunk_id="cz/sb/2012/89/2026-01-01/par_2235",
            unit=UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "2235"),
            text="§ 2235\nNájemní smlouvou se pronajímatel zavazuje přenechat byt.",
        ),
    )


def test_corpus_carries_its_version_and_the_chunk_size_limit(tmp_path: Path) -> None:
    corpus = read_corpus(write_corpus(tmp_path, [LEASE]))

    assert (corpus.version, corpus.max_chars) == ("v1", 8000)


def test_corpus_describes_each_file_by_its_hash_and_version(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE, PURCHASE])

    corpus = read_corpus(directory)

    assert corpus.files == (
        CorpusFile(
            name=CORPUS_OZ_FILE,
            sha256=hashlib.sha256((directory / CORPUS_OZ_FILE).read_bytes()).hexdigest(),
            version_id="cz/sb/2012/89/2026-01-01",
            retrieved_on="2026-11-27",
            chunk_count=2,
        ),
    )


def test_corpus_gives_the_paths_of_its_files_for_indexing(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE])

    assert read_corpus(directory).paths == (directory / CORPUS_OZ_FILE,)


def test_corpus_gives_the_units_it_skips(tmp_path: Path) -> None:
    description = 'max_chars = 8000\nskip = ["cz/sb/2012/89:paragraf:2079"]\n'

    corpus = read_corpus(write_corpus(tmp_path, [LEASE, PURCHASE], description))

    assert corpus.skipped == frozenset({UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "2079")})


def test_corpus_was_retrieved_on_the_day_of_its_newest_file(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE])
    newer = replace(OZ_ACT_VERSION, retrieved_on="2026-12-01")
    write_chunk_file(
        directory / "sb_1993_1.json",
        ChunkFile(act=replace(OZ_ACT, act_id="cz/sb/1993/1"), version=newer, chunks=[PURCHASE]),
    )

    assert read_corpus(directory).retrieved_on == date(2026, 12, 1)


def test_corpus_reads_its_files_in_the_order_of_their_names(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE])
    other_act = replace(OZ_ACT, act_id="cz/sb/1993/1")
    write_chunk_file(
        directory / "sb_1993_1.json",
        ChunkFile(act=other_act, version=OZ_ACT_VERSION, chunks=[PURCHASE]),
    )

    corpus = read_corpus(directory)

    assert [document.unit.act_id for document in corpus.documents] == [
        "cz/sb/1993/1",
        "cz/sb/2012/89",
    ]


def test_corpus_leaves_out_the_units_its_description_skips(tmp_path: Path) -> None:
    directory = write_corpus(
        tmp_path,
        [LEASE, PURCHASE],
        description='max_chars = 8000\nskip = ["cz/sb/2012/89:paragraf:2079"]\n',
    )

    corpus = read_corpus(directory)

    assert [document.unit.number for document in corpus.documents] == ["2235"]


def test_corpus_knows_which_units_it_holds(tmp_path: Path) -> None:
    parts = [
        corpus_chunk("3080", "První část.", id="par_3080#1", part=1, part_count=2),
        corpus_chunk("3080", "Druhá část.", id="par_3080#2", part=2, part_count=2),
    ]

    corpus = read_corpus(write_corpus(tmp_path, parts))

    assert corpus.units() == frozenset({UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, "3080")})


def test_directory_without_a_description_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CorpusError, match=r"chybí popis korpusu corpus\.toml"):
        read_corpus(tmp_path)


def test_description_without_the_chunk_size_limit_is_refused(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE], description="")

    with pytest.raises(CorpusError, match=r"corpus\.toml: chybí pole max_chars"):
        read_corpus(directory)


def test_malformed_skipped_unit_is_refused(tmp_path: Path) -> None:
    directory = write_corpus(tmp_path, [LEASE], description='max_chars = 8000\nskip = ["§ 1"]\n')

    with pytest.raises(CorpusError, match=r"corpus\.toml: .*AKT:JEDNOTKA:ČÍSLO"):
        read_corpus(directory)


def test_corpus_without_any_chunk_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CorpusError, match="neobsahuje žádný chunk"):
        read_corpus(write_corpus(tmp_path, []))
