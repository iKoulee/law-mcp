"""Testy prvotního naplnění a měsíční aktualizace jedním příkazem."""

from __future__ import annotations

import gzip
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

import indexer
import law_update
from conftest import DUMP_FIXTURES, DUMP_PUBLISHED_AT, FakeDumpServer, FakeSentenceTransformers
from metadata_store import METADATA_FILE_NAME, SqliteMetadataStore

DAY = date(2026, 12, 2)
NEXT_NIGHT = DUMP_PUBLISHED_AT + timedelta(days=1)
TREATY = "1/2000 Sb. m. s."
ACTS = [
    {
        "iri": "esel-esb:eli/cz/sm/2000/1",
        "akt-citace": TREATY,
        "akt-název-vyhlášený": "Sdělení o sjednání Dohody s Tuniskem",
    }
]


def compressed(document: object) -> bytes:
    return gzip.compress(json.dumps(document, ensure_ascii=False).encode())


@pytest.fixture
def published_dumps(dump_server: FakeDumpServer) -> FakeDumpServer:
    """Server s výřezy dumpů 001, 003 a 004 a s katalogem aktů v dumpech 002 a 007."""
    for name, fixture in (
        ("001PravniAktZneni.json.gz", "versions_excerpt.json"),
        ("003PravniAktZneniFragment.json.gz", "nodes_excerpt.json"),
        ("004PravniAktFragment.json.gz", "texts_excerpt.json"),
    ):
        dump_server.publish(name, gzip.compress((DUMP_FIXTURES / fixture).read_bytes()))
    dump_server.publish("002PravniAkt.json.gz", compressed({"položky": ACTS}))
    dump_server.publish("007PravniAktKonsolidacniVazba.json.gz", compressed({"položky": []}))
    return dump_server


def run_update(server: FakeDumpServer, work: Path, db: Path, *options: str) -> None:
    arguments = ["--work", str(work), "--db", str(db), *options]
    law_update.main(arguments, opener=server.urlopen, today=DAY)


def test_update_fills_a_new_database_with_the_versions_in_scope(
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    tmp_path: Path,
) -> None:
    db = tmp_path / "law_db"

    run_update(published_dumps, tmp_path / "esbirka", db)

    store = SqliteMetadataStore(db / METADATA_FILE_NAME)
    assert TREATY in [act.citation for act in store.acts()]


def test_update_loads_the_model_on_the_given_device(
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    tmp_path: Path,
) -> None:
    run_update(published_dumps, tmp_path / "esbirka", tmp_path / "law_db", "--device", "cuda")

    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cuda")]


def test_update_without_download_reads_the_dumps_already_in_the_work_directory(
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    tmp_path: Path,
) -> None:
    run_update(published_dumps, tmp_path / "esbirka", tmp_path / "law_db")
    offline = FakeDumpServer()

    run_update(offline, tmp_path / "esbirka", tmp_path / "law_db", "--no-download")

    assert offline.requests == []


def test_update_stops_with_a_message_when_a_dump_cannot_be_downloaded(
    dump_server: FakeDumpServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_update(dump_server, tmp_path / "esbirka", tmp_path / "law_db")

    assert exit_info.value.code == 1
    assert "Chyba: 001PravniAktZneni.json.gz: server odpověděl 404" in capsys.readouterr().err
    assert not (tmp_path / "law_db").exists()


def test_update_names_the_dumps_it_downloaded_and_those_that_did_not_change(
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_update(published_dumps, tmp_path / "esbirka", tmp_path / "law_db")
    published_dumps.publish("002PravniAkt.json.gz", compressed({"položky": ACTS}), NEXT_NIGHT)
    capsys.readouterr()

    run_update(published_dumps, tmp_path / "esbirka", tmp_path / "law_db")

    output = capsys.readouterr().out
    assert "Stažené dumpy: 002PravniAkt.json.gz\n" in output
    assert "Nezměněné dumpy: 001PravniAktZneni.json.gz, 003" in output


def test_update_lets_the_indexer_withdraw_the_given_number_of_versions(
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: index_calls.append(arguments))

    run_update(
        published_dumps, tmp_path / "esbirka", tmp_path / "law_db", "--allow-withdrawals", "40"
    )

    assert index_calls[0]["allowed_withdrawals"] == 40


def test_update_stops_with_a_message_when_no_version_has_a_chunk_file(
    published_dumps: FakeDumpServer,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("003PravniAktZneniFragment.json.gz", "004PravniAktFragment.json.gz"):
        published_dumps.publish(name, compressed({"položky": []}))

    with pytest.raises(SystemExit) as exit_info:
        run_update(published_dumps, tmp_path / "esbirka", tmp_path / "law_db")

    assert exit_info.value.code == 1
    assert "Chyba: Žádné znění nemá soubor chunků" in capsys.readouterr().err
