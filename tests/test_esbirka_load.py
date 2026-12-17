"""Testy prvotního naplnění z hromadných dumpů e-Sbírky."""

from __future__ import annotations

import gzip
import json
import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

import chunker_esbirka
import esbirka_load
from act_catalog import read_act_catalog
from chunk_file import read_chunk_file
from conftest import (
    CITATION_QUERY,
    DUMP_FIXTURES,
    FRAGMENTS_QUERY,
    VERSIONS_QUERY,
    FakeSparqlClient,
)
from esbirka_catalog import EsbirkaCatalog
from esbirka_corrections import Status, TomlCorrections
from esbirka_fragment_dump import DumpNode, DumpText
from esbirka_fragment_store import SqliteFragmentStore
from esbirka_load import (
    ChunkSettings,
    DumpFiles,
    ImportSummary,
    chunk_versions,
    import_dumps,
    main,
    version_catalog,
)
from esbirka_model import IRI_BASE, Version
from esbirka_scope import DEFAULT_HISTORY_FROM, History, VersionScope
from esbirka_version_dump import UnitCount, VersionRecord
from version_catalog import Validity, read_catalog

DAY = date(2026, 12, 2)


@pytest.fixture
def dumps(tmp_path: Path) -> DumpFiles:
    """Výřezy dumpů 001, 003, 004 a 008 zkomprimované jako originály."""
    directory = tmp_path / "dumps"
    directory.mkdir()
    files = DumpFiles.in_directory(directory)
    for fixture, dump in (
        ("versions_excerpt.json", files.versions),
        ("nodes_excerpt.json", files.nodes),
        ("texts_excerpt.json", files.texts),
        ("references_excerpt.json", files.references),
    ):
        dump.write_bytes(gzip.compress((DUMP_FIXTURES / fixture).read_bytes()))
    return files


@pytest.fixture
def store(tmp_path: Path) -> SqliteFragmentStore:
    return SqliteFragmentStore(tmp_path / "fragments.sqlite")


def write_correction_of_a_missing_article(corrections: Path) -> None:
    """Oprava smlouvy 1/2000, jejíž cíl ve smlouvě není."""
    treaty_corrections = corrections / "sm" / "2000" / "1.toml"
    treaty_corrections.parent.mkdir(parents=True)
    treaty_corrections.write_text(
        """
        [[correction]]
        id        = "smlouva-cl-99"
        target    = "Čl. 99"
        operation = "clear_group_heading"
        expect    = { group_heading = "Nadpis" }
        reason    = "Článek, který smlouva nemá."
        found     = 2026-12-02
        """,
        encoding="utf-8",
    )


@pytest.fixture
def settings(tmp_path: Path) -> ChunkSettings:
    return ChunkSettings(
        max_chars=8000, corrections=TomlCorrections(tmp_path / "corrections"), retrieved_on=DAY
    )


def test_import_keeps_the_nodes_and_texts_of_the_versions_in_scope(
    dumps: DumpFiles, store: SqliteFragmentStore
) -> None:
    summary = import_dumps(store, dumps, VersionScope(DAY))

    assert summary == ImportSummary(versions=4, nodes=82, texts=82, references=18)


def test_import_with_history_keeps_the_past_versions_in_force_since_its_start(
    dumps: DumpFiles, store: SqliteFragmentStore
) -> None:
    scope = VersionScope(date(1921, 3, 1), History(date(1921, 1, 1)))

    import_dumps(store, dumps, scope)

    selected = [
        selected.version.iri.removeprefix(f"{IRI_BASE}eli/cz/") for selected in store.versions()
    ]
    assert selected[:2] == ["sb/1921/14/1921-01-19", "sb/1921/14/1921-02-18"]


def test_import_keeps_every_published_version_also_outside_the_scope(
    dumps: DumpFiles, store: SqliteFragmentStore
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    published = [version.iri.removeprefix(f"{IRI_BASE}eli/cz/") for version in store.published()]
    assert published == [
        "sb/1919/621/1919-11-28",
        "sb/1921/14/0000-00-00",
        "sb/1921/14/1921-01-19",
        "sb/1921/14/1921-02-18",
        "sb/2012/89/2026-01-01",
        "sb/2012/89/2027-01-01",
        "sb/2015/136/2026-10-31",
        "sb/2024/10/0000-00-00",
        "sb/2024/10/2024-01-24",
        "sb/2024/10/2024-02-01",
        "sm/2000/1/0000-00-00",
    ]


def test_version_catalog_gives_each_published_version_its_validity(
    dumps: DumpFiles, store: SqliteFragmentStore
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    catalog = version_catalog(store.published())

    assert catalog.source_system == "esbirka"
    assert len(catalog.versions) == 11
    assert catalog.versions["cz/sb/2012/89/2026-01-01"] == Validity("2026-01-01", "2026-12-31")


def test_version_catalog_ends_the_promulgated_version_of_a_repealed_act_before_its_repeal(
    dumps: DumpFiles, store: SqliteFragmentStore
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    catalog = version_catalog(store.published())

    assert catalog.versions["cz/sb/1921/14/0000-00-00"] == Validity("1921-01-19", "1952-12-31")


def test_chunk_writes_a_chunk_file_for_each_version_with_text(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    assert [path.name for path in summary.written] == [
        "sb_2015_136_2026-10-31.json",
        "sm_2000_1_0000-00-00.json",
    ]


def test_chunk_removes_the_chunk_file_of_a_version_no_longer_in_scope(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    output = tmp_path / "chunks"
    output.mkdir()
    stale = output / "sb_2012_89_2025-01-01.json"
    stale.write_text("{}", encoding="utf-8")
    unrelated = output / "poznamky.json"
    unrelated.write_text("{}", encoding="utf-8")
    import_dumps(store, dumps, VersionScope(DAY))

    summary = chunk_versions(store, output, settings)

    assert summary.removed == [stale]
    assert sorted(path.name for path in output.iterdir()) == [
        "poznamky.json",
        "sb_2015_136_2026-10-31.json",
        "sm_2000_1_0000-00-00.json",
    ]


def test_chunk_file_from_dumps_equals_the_one_from_the_endpoint(
    dumps: DumpFiles,
    store: SqliteFragmentStore,
    settings: ChunkSettings,
    tmp_path: Path,
    sparql_client: FakeSparqlClient,
) -> None:
    sparql_client.respond_with_rows(CITATION_QUERY, [{"citation": "1/2000 Sb. m. s."}])
    sparql_client.respond_with_recording(VERSIONS_QUERY, "sm_2000_1_versions.json")
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "sm_2000_1_fragments.json")
    from_endpoint = tmp_path / "endpoint.json"
    chunker_esbirka.main(
        ["sm/2000/1", "--corrections", str(tmp_path / "corrections"), "-o", str(from_endpoint)],
        catalog=EsbirkaCatalog(sparql_client),
        today=DAY,
    )
    import_dumps(store, dumps, VersionScope(DAY))

    chunk_versions(store, tmp_path / "chunks", settings)

    from_dumps = read_chunk_file(tmp_path / "chunks" / "sm_2000_1_0000-00-00.json")
    # Název aktu vede jen dump 001 a odkazy jen dump 008, SPARQL endpoint ne.
    dumps_only = replace(from_dumps, act=replace(from_dumps.act, title=""), references=())
    assert dumps_only == read_chunk_file(from_endpoint)


def test_chunk_file_carries_the_title_of_the_act_from_dump_001(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    chunk_versions(store, tmp_path / "chunks", settings)

    chunk_file = read_chunk_file(tmp_path / "chunks" / "sm_2000_1_0000-00-00.json")
    assert chunk_file.act.title.startswith("Sdělení Ministerstva zahraničních věcí o sjednání")


def test_chunk_file_carries_the_references_of_its_version_from_dump_008(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    chunk_versions(store, tmp_path / "chunks", settings)

    chunk_file = read_chunk_file(tmp_path / "chunks" / "sm_2000_1_0000-00-00.json")
    assert [(ref.number, ref.target_number) for ref in chunk_file.references] == [
        ("3", "1"),
        ("3", "2"),
    ]


def test_chunk_skips_a_version_without_text_and_says_why(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    import_dumps(store, dumps, VersionScope(DAY))

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    assert [skipped.version.valid_from for skipped in summary.skipped] == [
        "2026-01-01",
        "2027-01-01",
    ]
    assert "nemá v e-Sbírce žádný fragment" in summary.skipped[0].reason


NOTICE = Version(
    iri=f"{IRI_BASE}eli/cz/sm/2001/7/0000-00-00", valid_from="2001-02-01", valid_to=None
)


def notice_store(store: SqliteFragmentStore, nodes: list[tuple[str, str, str]]) -> None:
    """Úložiště se sdělením ke smlouvě, jehož uzly jsou (cesta, hierarchie, typ fragmentu)."""
    store.reset()
    store.add_versions(
        [
            VersionRecord(
                version=NOTICE,
                document_id=1,
                act="sm/2001/7",
                citation="7/2001 Sb. m. s.",
                title="Sdělení Ministerstva zahraničních věcí",
                collection="sm",
                subtype="MSOZNAMENI",
                act_kind="NOPRAKT",
                publication_state="PUBLIKOV",
                repealed_on=None,
                units=UnitCount(),
            )
        ]
    )
    store.add_nodes(
        DumpNode(1, NOTICE.iri + path, hierarchy, None, fragment_id)
        for fragment_id, (path, hierarchy, _) in enumerate(nodes)
    )
    store.add_texts(
        DumpText(fragment_id, kind, f"text {fragment_id}")
        for fragment_id, (_, _, kind) in enumerate(nodes)
    )


def test_chunk_writes_a_version_without_units_as_its_whole_text(
    store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    notice_store(store, [("/dokument/norma/frag_1", "/1/", "Obecny_text")])

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    [written] = summary.written
    assert [chunk["unit"] for chunk in read_chunk_file(written).chunks] == ["cely_text"]


def test_chunk_skips_a_version_without_text_instead_of_writing_an_empty_file(
    store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    notice_store(store, [("/dokument/prefix/frag_1", "/1/", "Prefix")])

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    assert summary.written == []
    assert "nevznikl žádný chunk" in summary.skipped[0].reason


def test_chunk_skips_a_version_whose_units_share_a_node_path(
    store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    notice_store(
        store,
        [
            ("/dokument/norma/par_1", "/1/", "Paragraf"),
            ("/dokument/norma/par_1", "/2/", "Paragraf"),
        ],
    )

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    assert summary.written == []
    assert "stejné ID chunku" in summary.skipped[0].reason


def test_chunk_reviews_the_corrections_of_each_version(
    dumps: DumpFiles, store: SqliteFragmentStore, settings: ChunkSettings, tmp_path: Path
) -> None:
    write_correction_of_a_missing_article(tmp_path / "corrections")
    import_dumps(store, dumps, VersionScope(DAY))

    summary = chunk_versions(store, tmp_path / "chunks", settings)

    assert [(o.correction.id, o.status) for o in summary.corrections] == [
        ("smlouva-cl-99", Status.MISSING)
    ]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_import_reports_what_the_store_took(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = tmp_path / "fragments.sqlite"

    main(["import", str(dumps.versions.parent), "--store", str(store_path), "--date", "2026-12-02"])

    assert "Vybraná znění: 4, uzly: 82, texty: 82, odkazy: 18" in capsys.readouterr().out


def selected_after_cli_import(dumps: DumpFiles, tmp_path: Path, *options: str) -> list[str]:
    store_path = tmp_path / "fragments.sqlite"
    main(["import", str(dumps.versions.parent), "--store", str(store_path), *options])
    versions = SqliteFragmentStore(store_path).versions()
    return [selected.version.iri.removeprefix(f"{IRI_BASE}eli/cz/") for selected in versions]


def test_cli_import_keeps_the_past_versions_since_the_start_of_history(
    dumps: DumpFiles, tmp_path: Path
) -> None:
    options = ("--date", "1921-03-01", "--history-from", "1921-01-01")

    selected = selected_after_cli_import(dumps, tmp_path, *options)

    assert "sb/1921/14/1921-01-19" in selected


def scope_of_cli_import(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *options: str
) -> VersionScope:
    scopes: list[VersionScope] = []

    def importing(store: object, dumps: DumpFiles, scope: VersionScope) -> ImportSummary:
        scopes.append(scope)
        return ImportSummary(versions=0, nodes=0, texts=0, references=0)

    monkeypatch.setattr(esbirka_load, "import_dumps", importing)
    main(["import", str(tmp_path), "--store", str(tmp_path / "f.sqlite"), *options])
    return scopes[0]


def test_cli_import_adds_the_repealed_acts_to_history_when_asked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    options = ("--date", "2026-12-02", "--history-from", "2020-01-01", "--repealed-acts")

    scope = scope_of_cli_import(monkeypatch, tmp_path, *options)

    assert scope == VersionScope(DAY, History(date(2020, 1, 1), repealed_acts=True))


def test_cli_import_by_default_keeps_the_history_since_the_default_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scope = scope_of_cli_import(monkeypatch, tmp_path, "--date", "2026-12-02")

    assert scope == VersionScope(DAY, History(DEFAULT_HISTORY_FROM))


def test_cli_import_without_history_keeps_only_the_effective_and_future_versions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scope = scope_of_cli_import(monkeypatch, tmp_path, "--date", "2026-12-02", "--no-history")

    assert scope == VersionScope(DAY)


def test_cli_import_refuses_repealed_acts_without_history(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(
            [
                "import",
                str(dumps.versions.parent),
                "--store",
                str(tmp_path / "f.sqlite"),
                "--no-history",
                "--repealed-acts",
            ]
        )

    assert exit_info.value.code == 1
    assert "--no-history" in capsys.readouterr().err
    assert not (tmp_path / "f.sqlite").exists()


def imported_store(dumps: DumpFiles, tmp_path: Path) -> Path:
    store_path = tmp_path / "fragments.sqlite"
    import_dumps(SqliteFragmentStore(store_path), dumps, VersionScope(DAY))
    return store_path


def run_chunk(store_path: Path, output: Path, *extra: str) -> None:
    corrections = store_path.parent / "corrections"
    catalog = store_path.parent / "catalog.json"
    paths = ["--store", str(store_path), "--output", str(output), "--corrections", str(corrections)]
    main(["chunk", *paths, "--catalog", str(catalog), *extra], today=DAY)


def test_cli_chunk_writes_chunk_files_and_reports_them(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "chunks"

    run_chunk(imported_store(dumps, tmp_path), output)

    assert sorted(path.name for path in output.iterdir()) == [
        "sb_2015_136_2026-10-31.json",
        "sm_2000_1_0000-00-00.json",
    ]
    assert "Zapsané soubory chunků: 2" in capsys.readouterr().out


def test_cli_chunk_names_each_skipped_version_with_its_reason(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_chunk(imported_store(dumps, tmp_path), tmp_path / "chunks")

    captured = capsys.readouterr()
    assert "Přeskočená znění: 2" in captured.out
    assert "Přeskočeno cz/sb/2012/89/2026-01-01: Znění" in captured.err


def test_cli_chunk_exits_with_error_before_import(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run_chunk(tmp_path / "fragments.sqlite", tmp_path / "chunks")

    assert exit_info.value.code == 1
    assert "Spusť nejdřív krok import." in capsys.readouterr().err


def test_cli_chunk_exits_with_error_on_a_broken_corrections_file(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "corrections" / "sm" / "2000" / "1.toml"
    broken.parent.mkdir(parents=True)
    broken.write_text("[[correction]]\nid = ", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        run_chunk(imported_store(dumps, tmp_path), tmp_path / "chunks")

    assert exit_info.value.code == 1
    assert "1.toml" in capsys.readouterr().err


def test_cli_import_exits_with_error_when_a_dump_is_missing(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dumps.texts.unlink()

    with pytest.raises(SystemExit) as exit_info:
        main(["import", str(dumps.versions.parent), "--store", str(tmp_path / "f.sqlite")])

    assert exit_info.value.code == 1
    assert "004PravniAktFragment.json.gz" in capsys.readouterr().err


def test_cli_chunk_reports_the_number_of_chunks(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "chunks"

    run_chunk(imported_store(dumps, tmp_path), output)

    written = sum(len(read_chunk_file(path).chunks) for path in output.iterdir())
    assert f"Chunky: {written}" in capsys.readouterr().out


def test_cli_chunk_warns_about_corrections_that_did_not_apply(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_correction_of_a_missing_article(tmp_path / "corrections")

    run_chunk(imported_store(dumps, tmp_path), tmp_path / "chunks")

    assert "Varování: oprava smlouva-cl-99 (Čl. 99) se neuplatnila" in capsys.readouterr().err


def test_cli_chunk_writes_the_catalog_of_published_versions(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = imported_store(dumps, tmp_path)

    run_chunk(store_path, tmp_path / "chunks")

    catalog = read_catalog(tmp_path / "catalog.json")
    assert catalog == version_catalog(SqliteFragmentStore(store_path).published())
    assert "Katalog vyhlášených znění: 11" in capsys.readouterr().out


def test_cli_chunk_names_each_removed_chunk_file(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "chunks"
    output.mkdir()
    (output / "sb_2012_89_2025-01-01.json").write_text("{}", encoding="utf-8")

    run_chunk(imported_store(dumps, tmp_path), output)

    printed = capsys.readouterr().out
    assert "Smazané soubory znění mimo rozsah: 1" in printed
    assert "Smazáno sb_2012_89_2025-01-01.json" in printed


def test_cli_chunk_refuses_a_store_without_published_versions_before_writing(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = imported_store(dumps, tmp_path)
    with sqlite3.connect(store_path) as connection:
        connection.execute("DROP TABLE published_version")
    output = tmp_path / "chunks"

    with pytest.raises(SystemExit) as exit_info:
        run_chunk(store_path, output)

    assert exit_info.value.code == 1
    assert "Spusť nejdřív krok import." in capsys.readouterr().err
    assert not output.exists()


def test_cli_chunk_refuses_a_store_without_references_before_writing(
    dumps: DumpFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = imported_store(dumps, tmp_path)
    with sqlite3.connect(store_path) as connection:
        connection.execute("DROP TABLE unit_reference")
    output = tmp_path / "chunks"

    with pytest.raises(SystemExit) as exit_info:
        run_chunk(store_path, output)

    assert exit_info.value.code == 1
    assert "nemá odkazy" in capsys.readouterr().err
    assert not output.exists()


def test_cli_acts_writes_the_catalog_of_all_acts_and_their_amendments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_act_dumps(tmp_path / "dumps")
    output = tmp_path / "acts.json"

    main(["acts", str(tmp_path / "dumps"), "--output", str(output)])

    catalog = read_act_catalog(output)
    assert [act.citation for act in catalog.acts] == ["89/2012 Sb."]
    assert "Akty: 1, novely: 0, změny jednotek: 0, zrušené akty: 0" in capsys.readouterr().out


@pytest.mark.parametrize(
    "dump",
    ["001PravniAktZneni.json.gz", "002PravniAkt.json.gz", "007PravniAktKonsolidacniVazba.json.gz"],
)
def test_cli_acts_exits_with_error_when_a_dump_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], dump: str
) -> None:
    write_act_dumps(tmp_path / "dumps")
    (tmp_path / "dumps" / dump).unlink()

    with pytest.raises(SystemExit) as exit_info:
        main(["acts", str(tmp_path / "dumps"), "--output", str(tmp_path / "acts.json")])

    assert exit_info.value.code == 1
    assert dump in capsys.readouterr().err
    assert not (tmp_path / "acts.json").exists()


def write_act_dumps(directory: Path) -> None:
    directory.mkdir()
    act = {
        "iri": "esel-esb:eli/cz/sb/2012/89",
        "akt-citace": "89/2012 Sb.",
        "akt-název-vyhlášený": "Zákon občanský zákoník",
    }
    for name, items in (
        ("001PravniAktZneni.json.gz", []),
        ("002PravniAkt.json.gz", [act]),
        ("007PravniAktKonsolidacniVazba.json.gz", []),
    ):
        document = json.dumps({"položky": items}, ensure_ascii=False)
        (directory / name).write_bytes(gzip.compress(document.encode()))
