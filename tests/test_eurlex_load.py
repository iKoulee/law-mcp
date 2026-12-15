"""Naplnění aktů EU z Cellaru: metadata, obsah znění v rozsahu, chunky a katalogy."""

from __future__ import annotations

import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import lancedb
import pytest

import eurlex_load
from act_aliases import DEFAULT_ALIASES_FILE, read_aliases
from act_catalog import read_act_catalog
from chunk_file import read_chunk_file
from chunk_table import ChunkTable
from conftest import (
    FakeCellar,
    FakeHttpResponse,
    FakeSparqlClient,
    formex_fixture,
    formex_zip,
    respond_with_cellar_acts,
)
from embedding import EmbeddingModel
from eurlex_catalog import CellarCatalog
from eurlex_download import FormexDownloader
from eurlex_load import ChunkSettings, LoadDays, chunk_versions, read_metadata
from indexer import TABLE_NAME, index
from law_library import ActOutsideDatabaseError, LawLibrary
from law_model import Amendment, ApplicationDay, ApplicationKind, Correction
from law_search import VectorSearch
from metadata_store import SqliteMetadataStore
from sparql_client import Row
from version_catalog import read_catalog

EIDAS = "32014R0910"
EIDAS_2024_10_18 = "02014R0910-20241018"
CONSOLIDATED_MAIN = "CL2014R0910CS0020030.0001.xml"
ACTS_QUERY = "cdm:expression_title"
CONSOLIDATED_QUERY = "cdm:act_consolidated_date"
TODAY = date(2026, 12, 12)


@pytest.fixture
def cellar_catalog(sparql_client: FakeSparqlClient) -> CellarCatalog:
    """Katalog Cellaru nad nahranými odpověďmi pro eIDAS a jeho novely."""
    respond_with_cellar_acts(sparql_client)
    sparql_client.respond_with_recording(CONSOLIDATED_QUERY, "cellar_eidas_consolidated.json")
    return CellarCatalog(sparql_client)


def test_metadata_names_the_versions_in_scope_with_their_documents(
    cellar_catalog: CellarCatalog,
) -> None:
    [eidas] = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY)).acts

    assert eidas.act.act_id == "eu/reg/2014/910"
    assert [(scoped.version.version_id, scoped.celex) for scoped in eidas.in_scope] == [
        ("eu/reg/2014/910/2024-10-18", "02014R0910-20241018")
    ]


def test_versions_in_scope_say_whether_they_consolidate_an_amendment(
    cellar_catalog: CellarCatalog,
) -> None:
    before_amendments = LoadDays(scope=date(2016, 1, 1), retrieved_on=TODAY)

    [eidas] = read_metadata(cellar_catalog, [EIDAS], before_amendments).acts

    assert [
        (scoped.version.valid_from, scoped.consolidates_amendment) for scoped in eidas.in_scope
    ] == [
        ("2014-09-17", False),
        ("2024-05-20", True),
        ("2024-10-18", True),
    ]


def test_version_catalog_lists_every_version_of_the_listed_acts(
    cellar_catalog: CellarCatalog,
) -> None:
    catalog = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY)).version_catalog

    assert catalog.source_system == "eurlex"
    assert sorted(catalog.versions) == [
        "eu/reg/2014/910/2014-09-17",
        "eu/reg/2014/910/2024-05-20",
        "eu/reg/2014/910/2024-10-18",
        "eu/reg/2014/910/oj",
    ]


def test_act_catalog_describes_the_amending_acts_too(cellar_catalog: CellarCatalog) -> None:
    catalog = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY)).act_catalog

    assert [(act.act_id, act.citation) for act in catalog.acts] == [
        ("eu/reg/2014/910", "nařízení (EU) č. 910/2014"),
        ("eu/reg/2024/1183", "nařízení (EU) 2024/1183"),
        ("eu/dir/2022/2555", "směrnice (EU) 2022/2555"),
    ]
    assert catalog.amendments == [
        Amendment("eu/reg/2024/1183", "eu/reg/2014/910", "2024-05-20"),
        Amendment("eu/dir/2022/2555", "eu/reg/2014/910", "2024-10-18"),
    ]


def test_act_catalog_carries_the_czech_corrections_of_the_listed_acts(
    cellar_catalog: CellarCatalog,
) -> None:
    catalog = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY)).act_catalog

    assert catalog.corrections == [
        Correction(
            "eu/reg/2014/910",
            "2014-11-12",
            "32014R0910R(01)",
            "http://data.europa.eu/eli/reg/2014/910/corrigendum/2014-11-12/oj",
        )
    ]


def test_act_catalog_carries_the_application_days_of_the_listed_acts(
    cellar_catalog: CellarCatalog,
) -> None:
    catalog = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY)).act_catalog

    assert catalog.application_days == [
        ApplicationDay("eu/reg/2014/910", "2014-09-17", ApplicationKind.PART, "čl. 52 odst. 2"),
        ApplicationDay("eu/reg/2014/910", "2016-07-01", ApplicationKind.ACT, "čl. 52 odst. 2"),
    ]


@pytest.fixture
def eidas_packages(cellar: FakeCellar, tmp_path: Path) -> FormexDownloader:
    """Cellar s balíky textu eIDAS v Úředním věstníku a jeho konsolidovaného znění 2024-10-18."""
    for celex, fixture in ((EIDAS, "eidas_oj"), (EIDAS_2024_10_18, "eidas_consolidated")):
        package = formex_zip(tmp_path / f"{celex}.zip", formex_fixture(fixture))
        cellar.publish(celex, package.read_bytes())
    return FormexDownloader(cellar.urlopen, tmp_path / "formex")


def test_version_in_scope_gets_a_chunk_file_with_the_recitals_of_the_official_journal(
    cellar_catalog: CellarCatalog, eidas_packages: FormexDownloader, tmp_path: Path
) -> None:
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))

    chunk_versions(metadata, eidas_packages, ChunkSettings(tmp_path / "chunks"))

    written = read_chunk_file(tmp_path / "chunks" / "reg_2014_910_2024-10-18.json")
    assert (written.act.act_id, written.version.version_id) == (
        "eu/reg/2014/910",
        "eu/reg/2014/910/2024-10-18",
    )
    assert [chunk["label"] for chunk in written.chunks][:4] == [
        "bod 1 odůvodnění",
        "bod 2 odůvodnění",
        "bod 3 odůvodnění",
        "Čl. 1",
    ]


def test_version_without_czech_formex_is_skipped_with_the_reason(
    cellar_catalog: CellarCatalog, eidas_packages: FormexDownloader, tmp_path: Path
) -> None:
    before_last = LoadDays(scope=date(2024, 6, 1), retrieved_on=TODAY)
    metadata = read_metadata(cellar_catalog, [EIDAS], before_last)

    summary = chunk_versions(metadata, eidas_packages, ChunkSettings(tmp_path / "chunks"))

    assert [path.name for path in summary.written] == ["reg_2014_910_2024-10-18.json"]
    [skipped] = summary.skipped
    assert skipped.version.version_id == "eu/reg/2014/910/2024-05-20"
    assert "02014R0910-20240520" in skipped.reason


def test_act_without_czech_official_journal_text_has_versions_without_recitals(
    cellar_catalog: CellarCatalog, cellar: FakeCellar, tmp_path: Path
) -> None:
    consolidated = formex_zip(tmp_path / "consolidated.zip", formex_fixture("eidas_consolidated"))
    cellar.publish(EIDAS_2024_10_18, consolidated.read_bytes())
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))

    summary = chunk_versions(
        metadata,
        FormexDownloader(cellar.urlopen, tmp_path / "formex"),
        ChunkSettings(tmp_path / "chunks"),
    )

    written = read_chunk_file(summary.written[0])
    assert written.chunks[0]["label"] == "Čl. 1"
    [missing] = summary.without_recitals
    assert (missing.act.act_id, EIDAS in missing.reason) == ("eu/reg/2014/910", True)


def test_missing_official_journal_text_in_scope_is_asked_for_once(
    sparql_client: FakeSparqlClient, cellar: FakeCellar, tmp_path: Path
) -> None:
    respond_with_cellar_acts(sparql_client)
    sparql_client.respond_with_rows(CONSOLIDATED_QUERY, [])
    metadata = read_metadata(CellarCatalog(sparql_client), [EIDAS], LoadDays(TODAY, TODAY))
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    assert [skipped.version.version_id for skipped in summary.skipped] == ["eu/reg/2014/910/oj"]
    assert cellar.requested == [EIDAS]


def test_version_with_an_unreadable_package_is_skipped_with_the_reason(
    cellar_catalog: CellarCatalog, cellar: FakeCellar, tmp_path: Path
) -> None:
    official_journal = formex_zip(tmp_path / "oj.zip", formex_fixture("eidas_oj"))
    cellar.publish(EIDAS, official_journal.read_bytes())
    cellar.publish(EIDAS_2024_10_18, b"not a zip")
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    [skipped] = summary.skipped
    assert "není zip" in skipped.reason


def test_version_without_articles_or_annexes_is_skipped(
    cellar_catalog: CellarCatalog, cellar: FakeCellar, tmp_path: Path
) -> None:
    files = formex_fixture("eidas_consolidated")
    files[CONSOLIDATED_MAIN] = b"<CONS.ACT><CONS.DOC><ENACTING.TERMS/></CONS.DOC></CONS.ACT>"
    cellar.publish(EIDAS, formex_zip(tmp_path / "oj.zip", formex_fixture("eidas_oj")).read_bytes())
    cellar.publish(EIDAS_2024_10_18, formex_zip(tmp_path / "cons.zip", files).read_bytes())
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    assert (summary.written, [skipped.reason for skipped in summary.skipped]) == (
        [],
        ["Znění nemá žádný článek ani přílohu."],
    )


def test_version_with_two_units_of_one_id_is_skipped(
    cellar_catalog: CellarCatalog, cellar: FakeCellar, tmp_path: Path
) -> None:
    article = "<ARTICLE><TI.ART>Článek 1</TI.ART><ALINEA>Text.</ALINEA></ARTICLE>"
    files = formex_fixture("eidas_consolidated")
    files[CONSOLIDATED_MAIN] = (
        f"<CONS.ACT><CONS.DOC><ENACTING.TERMS>{article * 2}</ENACTING.TERMS></CONS.DOC></CONS.ACT>"
    ).encode()
    cellar.publish(EIDAS, formex_zip(tmp_path / "oj.zip", formex_fixture("eidas_oj")).read_bytes())
    cellar.publish(EIDAS_2024_10_18, formex_zip(tmp_path / "cons.zip", files).read_bytes())
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    [skipped] = summary.skipped
    assert "eu/reg/2014/910/2024-10-18/art_1" in skipped.reason


def test_chunk_files_of_versions_out_of_scope_are_removed(
    cellar_catalog: CellarCatalog, eidas_packages: FormexDownloader, tmp_path: Path
) -> None:
    output = tmp_path / "chunks"
    output.mkdir()
    (output / "reg_2014_910_2024-05-20.json").write_text("{}")
    (output / "notes.txt").write_text("")
    metadata = read_metadata(cellar_catalog, [EIDAS], LoadDays(TODAY, TODAY))

    summary = chunk_versions(metadata, eidas_packages, ChunkSettings(output))

    assert [path.name for path in summary.removed] == ["reg_2014_910_2024-05-20.json"]
    assert sorted(path.name for path in output.iterdir()) == [
        "notes.txt",
        "reg_2014_910_2024-10-18.json",
    ]


def eidas_list(tmp_path: Path) -> Path:
    act_list = tmp_path / "eurlex_acts.toml"
    act_list.write_text(f'acts = ["{EIDAS}"]\n', encoding="utf-8")
    return act_list


def test_command_writes_chunk_files_and_both_catalogs_into_the_work_directory(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    tmp_path: Path,
) -> None:
    work = tmp_path / "eurlex"
    arguments = ["--acts", str(eidas_list(tmp_path)), "--work", str(work)]

    eurlex_load.main(arguments, client=sparql_client, opener=cellar.urlopen, today=TODAY)

    assert [path.name for path in (work / "chunks").iterdir()] == ["reg_2014_910_2024-10-18.json"]
    assert len(read_catalog(work / "catalog.json").versions) == 4
    assert len(read_act_catalog(work / "acts.json").acts) == 3


def test_command_counts_the_corrections_and_application_days_of_the_act_catalog(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work = tmp_path / "eurlex"
    arguments = ["--acts", str(eidas_list(tmp_path)), "--work", str(work)]

    eurlex_load.main(arguments, client=sparql_client, opener=cellar.urlopen, today=TODAY)

    assert (
        "Katalog aktů: 3, novely: 2, opravy: 1, dny použitelnosti: 2 (" in capsys.readouterr().out
    )


def test_command_with_an_act_cellar_does_not_know_writes_nothing(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    cellar: FakeCellar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    act_list = tmp_path / "eurlex_acts.toml"
    act_list.write_text(f'acts = ["{EIDAS}", "32099R9999"]\n', encoding="utf-8")
    work = tmp_path / "eurlex"

    with pytest.raises(SystemExit) as exit_info:
        eurlex_load.main(
            ["--acts", str(act_list), "--work", str(work)],
            client=sparql_client,
            opener=cellar.urlopen,
            today=TODAY,
        )

    assert exit_info.value.code == 1
    assert "Chyba: Cellar nezná akty 32099R9999." in capsys.readouterr().err
    assert not work.exists()
    assert cellar.requests == []


def test_command_with_an_invalid_act_list_stops_with_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    act_list = tmp_path / "eurlex_acts.toml"
    act_list.write_text("acts = []\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        eurlex_load.main(["--acts", str(act_list), "--work", str(tmp_path / "eurlex")])

    assert exit_info.value.code == 1
    assert "Chyba: eurlex_acts.toml nevede žádný akt." in capsys.readouterr().err


class UnreachableSparql:
    def select(self, query: str) -> list[Row]:
        raise urllib.error.URLError("timed out")


def test_command_stops_with_a_message_when_cellar_is_unreachable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        eurlex_load.main(
            ["--acts", str(eidas_list(tmp_path)), "--work", str(tmp_path / "eurlex")],
            client=UnreachableSparql(),
            today=TODAY,
        )

    assert exit_info.value.code == 1
    assert "Chyba: Cellar je nedostupný: <urlopen error timed out>" in capsys.readouterr().err


def refuse_connection(request: urllib.request.Request, timeout: float) -> FakeHttpResponse:
    raise urllib.error.URLError("connection refused")


def test_command_stops_before_writing_the_catalogs_when_a_package_cannot_be_downloaded(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work = tmp_path / "eurlex"

    with pytest.raises(SystemExit) as exit_info:
        eurlex_load.main(
            ["--acts", str(eidas_list(tmp_path)), "--work", str(work)],
            client=sparql_client,
            opener=refuse_connection,
            today=TODAY,
        )

    assert exit_info.value.code == 1
    assert f"Chyba: {EIDAS}: <urlopen error connection refused>" in capsys.readouterr().err
    assert not (work / "catalog.json").exists()
    assert not (work / "acts.json").exists()


def test_command_names_the_skipped_versions_and_why(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    arguments = ["--acts", str(eidas_list(tmp_path)), "--work", str(tmp_path / "eurlex")]

    eurlex_load.main([*arguments, "--date", "2024-06-01"], sparql_client, cellar.urlopen, TODAY)

    output = capsys.readouterr()
    assert "Přeskočená znění: 1" in output.out
    assert (
        "Přeskočeno eu/reg/2014/910/2024-05-20: 02014R0910-20240520: Cellar nemá český Formex."
        in output.err
    )


def test_eidas_from_recordings_is_indexed_and_served(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    model: EmbeddingModel,
    tmp_path: Path,
) -> None:
    work = eurlex_load.EurlexWork(tmp_path / "eurlex")
    arguments = ["--acts", str(eidas_list(tmp_path)), "--work", str(work.root)]
    eurlex_load.main(arguments, client=sparql_client, opener=cellar.urlopen, today=TODAY)
    database = tmp_path / "law_db"

    index(
        sorted(work.chunks.iterdir()),
        database,
        model,
        catalogs=[read_catalog(work.catalog)],
        aliases=read_aliases(DEFAULT_ALIASES_FILE),
        act_catalogs=[read_act_catalog(work.acts)],
    )

    table = lancedb.connect(str(database)).open_table(TABLE_NAME)
    library = LawLibrary(
        catalog=SqliteMetadataStore(database / "metadata.sqlite"),
        chunks=ChunkTable(table),
        search=VectorSearch(table, lambda: model.embedder),
    )
    [eidas] = library.find_acts("eIDAS", TODAY).in_database
    assert (eidas.act.citation, eidas.version.version_id if eidas.version else None) == (
        "nařízení (EU) č. 910/2014",
        "eu/reg/2014/910/2024-10-18",
    )
    recital = library.provision("910/2014", "bod 3 odůvodnění", TODAY)
    assert recital.rows[0]["footnotes"][0].startswith("3) Směrnice Evropského parlamentu")
    article = library.provision("eIDAS", "čl. 5a", TODAY)
    assert len(article.rows) == 2
    assert [day.day for day in article.application_days] == ["2014-09-17", "2016-07-01"]
    with pytest.raises(ActOutsideDatabaseError) as outside:
        library.provision("(EU) 2024/1183", "čl. 1", TODAY)
    assert [act.act_id for act in outside.value.amended] == ["eu/reg/2014/910"]


def test_version_without_czech_formex_and_without_amendments_is_replaced_by_the_oj_text(
    cellar_catalog: CellarCatalog, eidas_packages: FormexDownloader, tmp_path: Path
) -> None:
    before_amendments = LoadDays(scope=date(2016, 1, 1), retrieved_on=TODAY)
    metadata = read_metadata(cellar_catalog, [EIDAS], before_amendments)

    summary = chunk_versions(metadata, eidas_packages, ChunkSettings(tmp_path / "chunks"))

    assert [path.name for path in summary.written] == [
        "reg_2014_910_oj.json",
        "reg_2014_910_2024-10-18.json",
    ]
    assert [
        (replaced.version.version_id, replaced.replacement.version_id)
        for replaced in summary.replaced
    ] == [("eu/reg/2014/910/2014-09-17", "eu/reg/2014/910/oj")]
    assert [skipped.version.version_id for skipped in summary.skipped] == [
        "eu/reg/2014/910/2024-05-20"
    ]


def test_unreadable_package_is_not_replaced_by_the_oj_text(
    cellar_catalog: CellarCatalog,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    tmp_path: Path,
) -> None:
    cellar.publish("02014R0910-20140917", b"not a zip")
    before_amendments = LoadDays(scope=date(2016, 1, 1), retrieved_on=TODAY)
    metadata = read_metadata(cellar_catalog, [EIDAS], before_amendments)

    summary = chunk_versions(metadata, eidas_packages, ChunkSettings(tmp_path / "chunks"))

    assert summary.replaced == []
    assert "není zip" in summary.skipped[0].reason


def test_version_is_skipped_when_the_oj_text_is_missing_too(
    cellar_catalog: CellarCatalog, cellar: FakeCellar, tmp_path: Path
) -> None:
    before_amendments = LoadDays(scope=date(2016, 1, 1), retrieved_on=TODAY)
    metadata = read_metadata(cellar_catalog, [EIDAS], before_amendments)
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    assert (summary.written, summary.replaced) == ([], [])
    assert summary.skipped[0].reason == "02014R0910-20140917: Cellar nemá český Formex."


def test_oj_text_replacing_two_versions_is_written_once(
    sparql_client: FakeSparqlClient, cellar: FakeCellar, tmp_path: Path
) -> None:
    respond_with_cellar_acts(sparql_client)
    sparql_client.respond_with_rows(
        CONSOLIDATED_QUERY,
        [
            {
                "version_celex": f"02014R0910-{day.replace('-', '')}",
                "valid_from": day,
                "consolidated_celex": EIDAS,
                "consolidated_eli": "http://data.europa.eu/eli/reg/2014/910/oj",
            }
            for day in ("2014-09-17", "2015-01-01")
        ],
    )
    cellar.publish(EIDAS, formex_zip(tmp_path / "oj.zip", formex_fixture("eidas_oj")).read_bytes())
    first_days = LoadDays(scope=date(2014, 10, 1), retrieved_on=TODAY)
    metadata = read_metadata(CellarCatalog(sparql_client), [EIDAS], first_days)
    downloader = FormexDownloader(cellar.urlopen, tmp_path / "formex")

    summary = chunk_versions(metadata, downloader, ChunkSettings(tmp_path / "chunks"))

    assert len(summary.replaced) == 2
    [written] = summary.written
    assert summary.chunks == len(read_chunk_file(written).chunks)


def test_command_names_the_versions_replaced_by_the_oj_text(
    cellar_catalog: CellarCatalog,
    sparql_client: FakeSparqlClient,
    eidas_packages: FormexDownloader,
    cellar: FakeCellar,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    arguments = ["--acts", str(eidas_list(tmp_path)), "--work", str(tmp_path / "eurlex")]

    eurlex_load.main([*arguments, "--date", "2016-01-01"], sparql_client, cellar.urlopen, TODAY)

    assert (
        "Nahrazeno eu/reg/2014/910/2014-09-17 textem v Úředním věstníku eu/reg/2014/910/oj "
        "(02014R0910-20140917: Cellar nemá český Formex.)"
    ) in capsys.readouterr().out
