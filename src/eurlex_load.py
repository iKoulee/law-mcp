"""
Naplnění aktů EU z Cellaru: metadata, texty znění v rozsahu, chunky a katalogy.

Nejdřív se přečtou metadata všech aktů ze seznamu (`eurlex_acts.toml`), a to
všechna, nebo nic: katalog znění, kterému by akt chyběl, by jeho znění z databáze
stáhl. Pak se stáhnou balíky Formexu: text v Úředním věstníku každého aktu
(nese body odůvodnění) a konsolidovaná znění v rozsahu. Do pracovního adresáře
přijdou soubory chunků (`chunks/`), katalog znění (`catalog.json`) a katalog aktů
s novelami (`acts.json`) pro indexer; balíky zůstávají v cache (`formex/`).

Použití:
  uv run python src/eurlex_load.py --work esbirka/eurlex
  uv run python src/indexer.py esbirka/eurlex/chunks/*.json --db ./law_db \
      --catalog esbirka/eurlex/catalog.json --acts esbirka/eurlex/acts.json
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import NoReturn, Protocol

from act_catalog import ActCatalog, write_act_catalog
from chunk import DuplicateChunkIdError
from chunk_file import ChunkFile, chunk_records, remove_stale_chunk_files, write_chunk_file
from chunker_eurlex import CHUNK_FILE_NAME, build_chunks, chunk_file_name
from eurlex_acts import DEFAULT_ACT_LIST_FILE, ActListError, read_act_list
from eurlex_catalog import SPARQL_ENDPOINT, CellarCatalog
from eurlex_download import FormexDownloader, FormexUnavailableError
from eurlex_formex import FormexText, FormexUnit, parse_text, read_package
from eurlex_model import (
    CellarAct,
    CellarApplicationDay,
    CellarCorrection,
    CellarError,
    ConsolidatedVersion,
    act_id,
    consolidated_version_id,
    describe_act,
    official_journal_version_id,
)
from eurlex_versions import (
    FoundAmendments,
    act_catalog,
    act_versions,
    amendments_of,
    consolidates_amendment,
    version_catalog,
    versions_in_scope,
)
from formex_markup import FormexError
from http_download import DownloadError, Opener, PacedOpener
from law_model import Act, ActVersion, ApplicationDay, Correction
from sparql_client import HttpSparqlClient, SparqlClient
from unit_splitting import MAX_CHUNK_CHARS
from version_catalog import VersionCatalog, write_catalog


class PackageSource(Protocol):
    """Odkud se berou balíky Formexu podle čísla CELEX (cache stažených z Cellaru)."""

    def package(self, celex: str) -> Path: ...


@dataclass(frozen=True)
class ChunkSettings:
    """Kam a jak se zapisují chunky znění."""

    output: Path  # adresář souborů chunků; nesmí ho sdílet e-Sbírka
    max_chars: int = MAX_CHUNK_CHARS


@dataclass(frozen=True)
class SkippedVersion:
    """Znění, ze kterého soubor chunků nevznikl, a proč."""

    version: ActVersion
    reason: str


@dataclass(frozen=True)
class ReplacedVersion:
    """Konsolidované znění bez českého textu, za které se indexuje text v Úředním věstníku.

    Znění nezapracovává žádnou novelu, takže text v Úředním věstníku je až na opravy týž.
    """

    version: ActVersion
    replacement: ActVersion
    reason: str


@dataclass(frozen=True)
class MissingRecitals:
    """Akt, jehož znění jsou bez bodů odůvodnění, protože chybí jeho text v Úředním věstníku."""

    act: Act
    reason: str


@dataclass(frozen=True)
class ChunkSummary:
    """Zapsané soubory chunků a přeskočená znění."""

    written: list[Path]
    chunks: int
    skipped: list[SkippedVersion]
    replaced: list[ReplacedVersion]
    without_recitals: list[MissingRecitals]
    removed: list[Path]  # soubory znění, která už v rozsahu nejsou


class ActSource(Protocol):
    """Odkud se berou metadata aktů EU (Cellar)."""

    def acts(self, celexes: Sequence[str]) -> list[CellarAct]: ...

    def consolidated_versions(self, celex: str) -> list[ConsolidatedVersion]: ...

    def application_days(self, celexes: Sequence[str]) -> list[CellarApplicationDay]: ...

    def corrections(self, celexes: Sequence[str]) -> list[CellarCorrection]: ...


@dataclass(frozen=True)
class LoadDays:
    """Den, ke kterému se určuje rozsah znění, a den stažení."""

    scope: date
    retrieved_on: date


@dataclass(frozen=True)
class ScopedVersion:
    """Znění v rozsahu a číslo CELEX dokumentu, který nese jeho text."""

    version: ActVersion
    celex: str
    consolidates_amendment: bool  # znění zapracovává jiný akt, ne jen akt sám a opravy


@dataclass(frozen=True)
class ListedAct:
    """Akt ze seznamu se všemi svými zněními a těmi, která se indexují."""

    act: Act
    versions: list[ActVersion]
    in_scope: list[ScopedVersion]
    amendments: FoundAmendments

    @property
    def official_journal(self) -> ScopedVersion:
        """Text aktu v Úředním věstníku jako znění s dokumentem aktu samého."""
        version = next(version for version in self.versions if version.is_promulgated)
        return ScopedVersion(version, self.act.source_key, consolidates_amendment=False)


@dataclass(frozen=True)
class Metadata:
    """Metadata všech aktů ze seznamu."""

    acts: list[ListedAct]
    amending_acts: list[Act]  # novely aktů seznamu, které samy v seznamu nejsou
    corrections: list[Correction] = field(default_factory=list)  # opravy českého textu
    application_days: list[ApplicationDay] = field(default_factory=list)

    @property
    def act_catalog(self) -> ActCatalog:
        """Katalog aktů seznamu a jejich novel s opravami a dny použitelnosti aktů seznamu."""
        catalog = act_catalog(
            [*(listed.act for listed in self.acts), *self.amending_acts],
            [amendment for listed in self.acts for amendment in listed.amendments.amendments],
        )
        return replace(
            catalog, corrections=self.corrections, application_days=self.application_days
        )

    @property
    def version_catalog(self) -> VersionCatalog:
        """Katalog všech znění aktů seznamu, i těch mimo rozsah."""
        return version_catalog(version for listed in self.acts for version in listed.versions)


def read_metadata(source: ActSource, celexes: Sequence[str], days: LoadDays) -> Metadata:
    """Metadata aktů seznamu a jejich novel; chyba u kteréhokoli aktu je `CellarError`."""
    listed = [_listed_act(source, cellar_act, days) for cellar_act in source.acts(celexes)]
    amending = _unlisted_amending_celexes(listed, celexes)
    act_ids = {listed_act.act.source_key: listed_act.act.act_id for listed_act in listed}
    return Metadata(
        acts=listed,
        amending_acts=[describe_act(act) for act in source.acts(amending)] if amending else [],
        corrections=[
            Correction(act_ids[found.act_celex], found.published_on, found.celex, found.eli)
            for found in source.corrections(celexes)
            if found.act_celex in act_ids
        ],
        application_days=[
            ApplicationDay(act_ids[found.act_celex], found.day, found.kind, found.provision)
            for found in source.application_days(celexes)
            if found.act_celex in act_ids
        ],
    )


def _unlisted_amending_celexes(listed: Sequence[ListedAct], celexes: Sequence[str]) -> list[str]:
    """CELEX novel aktů seznamu, které samy v seznamu nejsou, každá jednou."""
    amending = (celex for act in listed for celex in act.amendments.amending_celexes)
    return [celex for celex in dict.fromkeys(amending) if celex not in celexes]


def _listed_act(source: ActSource, cellar_act: CellarAct, days: LoadDays) -> ListedAct:
    consolidated = source.consolidated_versions(cellar_act.celex)
    versions = act_versions(cellar_act, consolidated, days.retrieved_on.isoformat())
    documents = _documents(cellar_act, consolidated)
    return ListedAct(
        act=describe_act(cellar_act),
        versions=versions,
        amendments=amendments_of(cellar_act, consolidated),
        in_scope=[
            ScopedVersion(version, *documents[version.version_id])
            for version in versions_in_scope(versions, days.scope)
        ],
    )


def _documents(
    cellar_act: CellarAct, consolidated: Sequence[ConsolidatedVersion]
) -> dict[str, tuple[str, bool]]:
    """Znění → CELEX dokumentu s jeho textem a zda zapracovává novelu.

    Text v Úředním věstníku je dokument aktu samého a žádnou novelu nezapracovává.
    """
    act_key = act_id(cellar_act.eli)
    documents = {official_journal_version_id(act_key): (cellar_act.celex, False)}
    for version in consolidated:
        documents[consolidated_version_id(act_key, version.valid_from)] = (
            version.celex,
            consolidates_amendment(cellar_act, version),
        )
    return documents


def chunk_versions(
    metadata: Metadata, packages: PackageSource, settings: ChunkSettings
) -> ChunkSummary:
    """Zapíše do `settings.output` soubor chunků každého znění v rozsahu.

    Soubory chunků jiných znění z adresáře smaže.
    Znění nese body odůvodnění z textu aktu v Úředním věstníku, konsolidované znění je nemá.
    Znění, které Cellar v českém Formexu nemá nebo jehož balíku parser nerozumí,
    přeskočí a v souhrnu řekne proč.
    """
    settings.output.mkdir(parents=True, exist_ok=True)
    writer = _ChunkWriter(settings)
    for listed in metadata.acts:
        writer.write_act(listed, _Texts(packages))
    return writer.summary(
        removed=remove_stale_chunk_files(settings.output, CHUNK_FILE_NAME, writer.written)
    )


class _VersionWithoutUnitsError(ValueError):
    """Text znění nemá žádný článek ani přílohu."""


# Text znění, který nejde použít, i když ho Cellar má.
_UNUSABLE_TEXT = (FormexError, _VersionWithoutUnitsError, DuplicateChunkIdError)


def _version_units(text: FormexText) -> list[FormexUnit]:
    """Články a přílohy znění; znění bez nich není k ničemu, i když má body odůvodnění."""
    if not text.units:
        raise _VersionWithoutUnitsError("Znění nemá žádný článek ani přílohu.")
    return text.units


class _Texts:
    """Texty dokumentů jednoho aktu; každý balík se čte jednou, i když chybí."""

    def __init__(self, packages: PackageSource) -> None:
        self._packages = packages
        self._texts: dict[str, FormexText | FormexUnavailableError | FormexError] = {}

    def text(self, celex: str) -> FormexText:
        """Text dokumentu; `FormexUnavailableError`, nemá-li ho Cellar česky, `FormexError`,
        nerozumí-li mu parser."""
        if celex not in self._texts:
            self._texts[celex] = self._read(celex)
        text = self._texts[celex]
        if isinstance(text, FormexText):
            return text
        raise text

    def _read(self, celex: str) -> FormexText | FormexUnavailableError | FormexError:
        try:
            return parse_text(read_package(self._packages.package(celex)))
        except (FormexUnavailableError, FormexError) as error:
            return error


@dataclass(frozen=True)
class _ActTexts:
    """Akt ze seznamu s texty svých dokumentů a body odůvodnění, které dostane každé znění."""

    listed: ListedAct
    texts: _Texts
    recitals: list[FormexUnit]


class _ChunkWriter:
    """Zapisuje soubory chunků znění jednoho aktu za druhým a vede souhrn."""

    def __init__(self, settings: ChunkSettings) -> None:
        self._settings = settings
        self._written: dict[str, Path] = {}  # znění → jeho soubor chunků
        self._chunk_count = 0
        self._skipped: list[SkippedVersion] = []
        self._replaced: list[ReplacedVersion] = []
        self._without_recitals: list[MissingRecitals] = []

    def write_act(self, listed: ListedAct, texts: _Texts) -> None:
        act = _ActTexts(listed, texts, self._recitals(listed.act, texts))
        for scoped in listed.in_scope:
            try:
                self._write(act, scoped)
            except FormexUnavailableError as error:
                if scoped.consolidates_amendment or scoped.version.is_promulgated:
                    self._skipped.append(SkippedVersion(scoped.version, str(error)))
                    continue
                self._replace(act, scoped, error)
            except _UNUSABLE_TEXT as error:
                self._skipped.append(SkippedVersion(scoped.version, str(error)))

    @property
    def written(self) -> list[Path]:
        return list(self._written.values())

    def summary(self, removed: list[Path]) -> ChunkSummary:
        return ChunkSummary(
            written=self.written,
            chunks=self._chunk_count,
            skipped=self._skipped,
            replaced=self._replaced,
            without_recitals=self._without_recitals,
            removed=removed,
        )

    def _recitals(self, act: Act, texts: _Texts) -> list[FormexUnit]:
        """Body odůvodnění z textu v Úředním věstníku; bez něj žádné."""
        try:
            return texts.text(act.source_key).recitals
        except (FormexUnavailableError, FormexError) as error:
            self._without_recitals.append(MissingRecitals(act, str(error)))
            return []

    def _replace(
        self, act: _ActTexts, scoped: ScopedVersion, unavailable: FormexUnavailableError
    ) -> None:
        """Za znění bez novel a bez českého textu zapíše text v Úředním věstníku (jednou)."""
        replacement = act.listed.official_journal
        try:
            self._write(act, replacement)
        except (FormexUnavailableError, *_UNUSABLE_TEXT):
            self._skipped.append(SkippedVersion(scoped.version, str(unavailable)))
            return
        self._replaced.append(
            ReplacedVersion(scoped.version, replacement.version, str(unavailable))
        )

    def _write(self, act: _ActTexts, scoped: ScopedVersion) -> None:
        version = scoped.version
        if version.version_id in self._written:
            return
        units = _version_units(act.texts.text(scoped.celex))
        chunks = build_chunks(version, [*act.recitals, *units], self._settings.max_chars)
        path = self._settings.output / chunk_file_name(version)
        write_chunk_file(path, ChunkFile(act.listed.act, version, chunk_records(chunks)))
        self._written[version.version_id] = path
        self._chunk_count += len(chunks)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DEFAULT_WORK = Path("esbirka/eurlex")
# Cellar žádá rozumné tempo; balíky se stahují po jednom.
REQUEST_PAUSE_SECONDS = 1.0


@dataclass(frozen=True)
class EurlexWork:
    """Pracovní adresář aktů EU: cache balíků, soubory chunků a oba katalogy."""

    root: Path

    @property
    def packages(self) -> Path:
        return self.root / "formex"

    @property
    def chunks(self) -> Path:
        return self.root / "chunks"

    @property
    def catalog(self) -> Path:
        return self.root / "catalog.json"

    @property
    def acts(self) -> Path:
        return self.root / "acts.json"

    def chunk_files(self) -> list[Path]:
        return sorted(self.chunks.glob("*.json"))


def main(
    argv: Sequence[str] | None = None,
    client: SparqlClient | None = None,
    opener: Opener | None = None,
    today: date | None = None,
) -> None:
    today = today or date.today()
    args = _parser(today).parse_args(argv)
    work = EurlexWork(args.work)
    catalog = CellarCatalog(client or HttpSparqlClient(SPARQL_ENDPOINT))
    try:
        celexes = read_act_list(args.acts)
        metadata = read_metadata(catalog, celexes, LoadDays(scope=args.date, retrieved_on=today))
    except (ActListError, CellarError) as error:
        _fail(str(error))
    except OSError as error:
        # Nedostupný server i chybový stav HTTP (URLError i HTTPError jsou OSError).
        _fail(f"Cellar je nedostupný: {error}")
    downloader = FormexDownloader(
        opener or PacedOpener(urllib.request.urlopen, REQUEST_PAUSE_SECONDS), work.packages
    )
    try:
        summary = chunk_versions(metadata, downloader, ChunkSettings(work.chunks, args.max_chars))
    except DownloadError as error:
        # Katalogy se bez úplných chunků nezapíší a aktualizace skončí dřív, než přijde indexer.
        _fail(str(error))
    write_catalog(work.catalog, metadata.version_catalog)
    write_act_catalog(work.acts, metadata.act_catalog)
    _report(summary, metadata, work)


def _fail(message: str) -> NoReturn:
    print(f"Chyba: {message}", file=sys.stderr)
    sys.exit(1)


def _parser(today: date) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Stáhni z Cellaru akty EU ze seznamu, rozděl jejich znění na chunky "
        "a zapiš katalogy pro indexer."
    )
    ap.add_argument(
        "--acts",
        type=Path,
        default=DEFAULT_ACT_LIST_FILE,
        help="Seznam aktů EU (výchozí: eurlex_acts.toml v repozitáři)",
    )
    ap.add_argument(
        "--work",
        type=Path,
        default=DEFAULT_WORK,
        help=f"Pracovní adresář: formex/, chunks/, catalog.json, acts.json (výchozí: {DEFAULT_WORK})",
    )
    ap.add_argument(
        "--date",
        type=date.fromisoformat,
        default=today,
        help="Den, ke kterému se určuje rozsah znění (výchozí: dnes)",
    )
    ap.add_argument(
        "--max-chars",
        type=int,
        default=MAX_CHUNK_CHARS,
        help=f"Delší jednotky rozděl na části po odstavcích (výchozí: {MAX_CHUNK_CHARS} znaků)",
    )
    return ap


def _report(summary: ChunkSummary, metadata: Metadata, work: EurlexWork) -> None:
    print(f"Zapsané soubory chunků: {len(summary.written)} ({work.chunks})")
    print(f"Chunky: {summary.chunks}")
    print(f"Přeskočená znění: {len(summary.skipped)}")
    for skipped in summary.skipped:
        print(f"Přeskočeno {skipped.version.version_id}: {skipped.reason}", file=sys.stderr)
    for replaced in summary.replaced:
        print(
            f"Nahrazeno {replaced.version.version_id} textem v Úředním věstníku "
            f"{replaced.replacement.version_id} ({replaced.reason})"
        )
    for missing in summary.without_recitals:
        print(f"Bez bodů odůvodnění {missing.act.citation}: {missing.reason}", file=sys.stderr)
    print(f"Smazané soubory znění mimo rozsah: {len(summary.removed)}")
    for removed in summary.removed:
        print(f"Smazáno {removed.name}")
    print(f"Katalog znění: {len(metadata.version_catalog.versions)} ({work.catalog})")
    catalog = metadata.act_catalog
    print(
        f"Katalog aktů: {len(catalog.acts)}, novely: {len(catalog.amendments)}, "
        f"opravy: {len(catalog.corrections)}, "
        f"dny použitelnosti: {len(catalog.application_days)} ({work.acts})"
    )


if __name__ == "__main__":
    main()
