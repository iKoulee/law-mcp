"""Testy prvotního naplnění a měsíční aktualizace jedním příkazem."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

import esbirka_load
import indexer
import law_update
from conftest import (
    DUMP_FIXTURES,
    DUMP_PUBLISHED_AT,
    FakeCellar,
    FakeDumpServer,
    FakeSentenceTransformers,
    FakeSparqlClient,
    formex_fixture,
    formex_zip,
)
from esbirka_scope import History, VersionScope
from law_update import Connections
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
EIDAS = "32014R0910"
EIDAS_2024_10_18 = "02014R0910-20241018"


def compressed(document: object) -> bytes:
    return gzip.compress(json.dumps(document, ensure_ascii=False).encode())


@pytest.fixture
def published_dumps(dump_server: FakeDumpServer) -> FakeDumpServer:
    """Server s výřezy dumpů 001, 003, 004 a 008 a s katalogem aktů v dumpech 002 a 007."""
    for name, fixture in (
        ("001PravniAktZneni.json.gz", "versions_excerpt.json"),
        ("003PravniAktZneniFragment.json.gz", "nodes_excerpt.json"),
        ("004PravniAktFragment.json.gz", "texts_excerpt.json"),
        ("008PravniAktOdkaz.json.gz", "references_excerpt.json"),
    ):
        dump_server.publish(name, gzip.compress((DUMP_FIXTURES / fixture).read_bytes()))
    dump_server.publish("002PravniAkt.json.gz", compressed({"položky": ACTS}))
    dump_server.publish("007PravniAktKonsolidacniVazba.json.gz", compressed({"položky": []}))
    return dump_server


@pytest.fixture
def connections(
    published_dumps: FakeDumpServer,
    sparql_client: FakeSparqlClient,
    cellar: FakeCellar,
    tmp_path: Path,
) -> Connections:
    """Dumpy e-Sbírky a Cellar s eIDAS: nahrané odpovědi SPARQL a balíky Formexu."""
    sparql_client.respond_with_recording("cdm:expression_title", "cellar_acts.json")
    sparql_client.respond_with_recording(
        "cdm:act_consolidated_date", "cellar_eidas_consolidated.json"
    )
    for celex, fixture in ((EIDAS, "eidas_oj"), (EIDAS_2024_10_18, "eidas_consolidated")):
        package = formex_zip(tmp_path / f"{celex}.zip", formex_fixture(fixture))
        cellar.publish(celex, package.read_bytes())
    return Connections(dumps=published_dumps.urlopen, cellar=sparql_client, formex=cellar.urlopen)


@dataclass(frozen=True)
class Update:
    """Spouští aktualizaci nad pracovním adresářem a databází v `root`."""

    connections: Connections
    root: Path

    @property
    def db(self) -> Path:
        return self.root / "law_db"

    @property
    def eurlex_acts(self) -> Path:
        return self.root / "eurlex_acts.toml"

    def run(self, *options: str) -> None:
        self.eurlex_acts.write_text(f'acts = ["{EIDAS}"]\n', encoding="utf-8")
        arguments = [
            *("--work", str(self.root / "esbirka"), "--db", str(self.db)),
            *("--eurlex-acts", str(self.eurlex_acts)),
            *options,
        ]
        law_update.main(arguments, self.connections, today=DAY)


@pytest.fixture
def update(connections: Connections, tmp_path: Path) -> Update:
    return Update(connections, tmp_path)


def test_update_fills_a_new_database_with_the_versions_in_scope(
    update: Update, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run()

    store = SqliteMetadataStore(update.db / METADATA_FILE_NAME)
    assert TREATY in [act.citation for act in store.acts()]


def test_update_indexes_the_listed_eu_acts_beside_the_sbirka(
    update: Update, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run()

    store = SqliteMetadataStore(update.db / METADATA_FILE_NAME)
    assert {TREATY, "nařízení (EU) č. 910/2014"} <= {act.citation for act in store.acts()}
    assert "nařízení (EU) 2024/1183" in [act.citation for act in store.catalog_acts()]


def test_update_gives_the_indexer_the_version_catalogs_of_both_sources(
    update: Update,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: index_calls.append(arguments))

    update.run()

    assert [catalog.source_system for catalog in index_calls[0]["catalogs"]] == [
        "esbirka",
        "eurlex",
    ]


def test_update_without_eurlex_asks_cellar_nothing_and_keeps_the_eu_acts(
    update: Update, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run()
    silent = FakeSparqlClient()

    Update(replace(update.connections, cellar=silent), update.root).run("--no-eurlex")

    assert silent.queries == []
    store = SqliteMetadataStore(update.db / METADATA_FILE_NAME)
    assert "nařízení (EU) č. 910/2014" in [act.citation for act in store.acts()]


def test_update_stops_before_indexing_when_cellar_does_not_know_a_listed_act(
    update: Update, capsys: pytest.CaptureFixture[str]
) -> None:
    without_acts = FakeSparqlClient()
    without_acts.respond_with_rows("cdm:expression_title", [])
    unknown = Update(replace(update.connections, cellar=without_acts), update.root)

    with pytest.raises(SystemExit) as exit_info:
        unknown.run()

    assert exit_info.value.code == 1
    assert f"Chyba: Cellar nezná akty {EIDAS}." in capsys.readouterr().err
    assert not unknown.db.exists()


def test_second_update_takes_the_formex_packages_from_the_work_directory(
    update: Update, cellar: FakeCellar, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run()
    downloaded = len(cellar.requests)

    update.run()

    assert len(cellar.requests) == downloaded
    assert sorted(path.name for path in (update.root / "esbirka/eurlex/formex").iterdir()) == [
        f"{EIDAS_2024_10_18}.zip",
        f"{EIDAS}.zip",
    ]


def test_update_loads_the_model_on_the_given_device(
    update: Update, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run("--device", "cuda")

    assert sentence_transformers.loaded == [("BAAI/bge-m3", "cuda")]


def test_update_without_download_reads_the_dumps_already_in_the_work_directory(
    update: Update, sentence_transformers: FakeSentenceTransformers
) -> None:
    update.run()
    offline = FakeDumpServer()

    Update(replace(update.connections, dumps=offline.urlopen), update.root).run("--no-download")

    assert offline.requests == []


def test_update_stops_with_a_message_when_a_dump_cannot_be_downloaded(
    dump_server: FakeDumpServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    without_dumps = Update(Connections(dumps=dump_server.urlopen), tmp_path)

    with pytest.raises(SystemExit) as exit_info:
        without_dumps.run()

    assert exit_info.value.code == 1
    assert "Chyba: 001PravniAktZneni.json.gz: server odpověděl 404" in capsys.readouterr().err
    assert not without_dumps.db.exists()


def test_update_names_the_dumps_it_downloaded_and_those_that_did_not_change(
    update: Update,
    published_dumps: FakeDumpServer,
    sentence_transformers: FakeSentenceTransformers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    update.run()
    published_dumps.publish("002PravniAkt.json.gz", compressed({"položky": ACTS}), NEXT_NIGHT)
    capsys.readouterr()

    update.run()

    output = capsys.readouterr().out
    assert "Stažené dumpy: 002PravniAkt.json.gz\n" in output
    assert "Nezměněné dumpy: 001PravniAktZneni.json.gz, 003" in output


def test_update_lets_the_indexer_withdraw_the_given_number_of_versions(
    update: Update,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: index_calls.append(arguments))

    update.run("--allow-withdrawals", "40")

    assert index_calls[0]["allowed_withdrawals"] == 40


def scopes_of_import(monkeypatch: pytest.MonkeyPatch) -> list[VersionScope]:
    """Rozsahy, se kterými aktualizace naplní úložiště; úložiště se naplní jako jindy."""
    scopes: list[VersionScope] = []
    importing = esbirka_load.import_dumps

    def recording(
        store: esbirka_load.FragmentImport, dumps: esbirka_load.DumpFiles, scope: VersionScope
    ) -> esbirka_load.ImportSummary:
        scopes.append(scope)
        return importing(store, dumps, scope)

    monkeypatch.setattr(esbirka_load, "import_dumps", recording)
    return scopes


def test_update_imports_the_history_from_the_given_start_with_the_repealed_acts(
    update: Update,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scopes = scopes_of_import(monkeypatch)

    update.run("--history-from", "2014-01-01", "--repealed-acts")

    assert scopes == [VersionScope(DAY, History(date(2014, 1, 1), repealed_acts=True))]


def test_update_refuses_repealed_acts_without_history_before_downloading(
    update: Update, published_dumps: FakeDumpServer, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        update.run("--no-history", "--repealed-acts")

    assert exit_info.value.code == 1
    assert "--repealed-acts" in capsys.readouterr().err
    assert not (update.root / "esbirka").exists()


def test_update_rebuilds_the_database_when_asked(
    update: Update,
    sentence_transformers: FakeSentenceTransformers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(indexer, "index", lambda **arguments: index_calls.append(arguments))

    update.run("--recreate")

    assert index_calls[0]["recreate"] is True


def test_update_stops_with_a_message_when_no_version_has_a_chunk_file(
    update: Update,
    published_dumps: FakeDumpServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("003PravniAktZneniFragment.json.gz", "004PravniAktFragment.json.gz"):
        published_dumps.publish(name, compressed({"položky": []}))

    with pytest.raises(SystemExit) as exit_info:
        update.run()

    assert exit_info.value.code == 1
    assert "Chyba: Žádné znění nemá soubor chunků" in capsys.readouterr().err
