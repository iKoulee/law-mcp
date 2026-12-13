"""
Záznamy znění z dumpu 001 (PravniAktZneni).

Záznam znění nese účinnost, údaje o aktu a seznam IRI všech fragmentů znění.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from esbirka_dump import DumpItem
from esbirka_model import IRI_BASE, Version

VERSIONS_DUMP = "001PravniAktZneni.json.gz"

IRI_PREFIX = "esel-esb:"  # zkrácený zápis IRI_BASE v dumpech
ACT_IRI_PREFIX = f"{IRI_PREFIX}eli/cz/"

# Uzel paragrafu, resp. článku má v IRI poslední segment „par_<označení>“, resp. „cl_<označení>“.
PARAGRAPH_SEGMENT = "par_"
ARTICLE_SEGMENT = "cl_"
# Hlavička přílohy („Příloha č. N“); blok přílohy samotný má jen obecné „frag_<id>“.
ATTACHMENT_SEGMENT = "priloha_"
UNIT_SEGMENTS = (PARAGRAPH_SEGMENT, ARTICLE_SEGMENT)


@dataclass(frozen=True)
class UnitCount:
    """Počty jednotek chunku ve znění."""

    paragraphs: int = 0
    articles: int = 0
    attachments: int = 0

    @property
    def total(self) -> int:
        return self.paragraphs + self.articles + self.attachments

    def __add__(self, other: UnitCount) -> UnitCount:
        return UnitCount(
            paragraphs=self.paragraphs + other.paragraphs,
            articles=self.articles + other.articles,
            attachments=self.attachments + other.attachments,
        )


@dataclass(frozen=True)
class VersionRecord:
    """Znění aktu, jak ho popisuje dump."""

    version: Version
    document_id: int  # dokument se stromem znění; uzly v dumpu 003 na něj odkazují
    act: str  # "sb/2012/89"
    citation: str  # citace aktu: "89/2012 Sb."
    title: str  # název aktu, jak byl vyhlášen: "Zákon občanský zákoník"
    collection: str  # kód sbírky: sb, sm, ul0, ul1
    subtype: str  # podtyp aktu z číselníku 017: ZAKON, VYHLASKA, MSSMLOUVA…
    act_kind: str  # druh právního aktu: NOPRAKT, CISTNOV (čistá novela), SMISNOV (smíšená)
    publication_state: str  # stav vyhlášení z číselníku 021: PUBLIKOV, DEPUBLIK, STORNO…
    repealed_on: str | None  # ISO datum zrušení aktu; None = akt není zrušen
    units: UnitCount


def version_record_from_item(item: DumpItem) -> VersionRecord:
    return VersionRecord(
        version=Version(
            iri=expand_iri(item["iri"]),
            valid_from=item["znění-datum-účinnosti-od"],
            valid_to=item["znění-datum-účinnosti-do"],
        ),
        document_id=item["znění-dokument-id"],
        act=item["akt-iri"].removeprefix(ACT_IRI_PREFIX),
        citation=item["akt-citace"],
        title=item["akt-název-vyhlášený"],
        collection=item["cis-esb-sbírka-položka"],
        subtype=_code(item["cis-esb-podtyp-právní-akt"]),
        act_kind=_code(item["cis-esb-druh-právního-aktu"]),
        publication_state=item["cis-esb-stav-vyhlášení-aktu-položka"],
        repealed_on=item["metadata-datum-zrušení"],
        units=count_units(fragment["iri"] for fragment in item["právní-akt-znění-fragment"]),
    )


def expand_iri(iri: str) -> str:
    """'esel-esb:eli/cz/sb/2012/89' → plné IRI, jaké vrací SPARQL endpoint."""
    return IRI_BASE + iri.removeprefix(IRI_PREFIX)


def count_units(fragment_iris: Iterable[str]) -> UnitCount:
    """Spočítá jednotky znění podle IRI jeho fragmentů, bez stahování textů.

    Paragraf nebo článek vnořený v jiné jednotce (citovaný v novelizačním bodu)
    zůstává součástí textu té jednotky, jako v `chunker_esbirka`.
    """
    last_segments = [
        segments[-1]
        for segments in (iri.split("/") for iri in fragment_iris)
        if not _is_inside_unit(segments[:-1])
    ]
    return UnitCount(
        paragraphs=_count_starting_with(last_segments, PARAGRAPH_SEGMENT),
        articles=_count_starting_with(last_segments, ARTICLE_SEGMENT),
        attachments=_count_starting_with(last_segments, ATTACHMENT_SEGMENT),
    )


def _code(codebook_reference: DumpItem) -> str:
    """{"iri": "esel-esb:cis-esb-…/položka/ZAKON"} → "ZAKON"."""
    iri: str = codebook_reference["iri"]
    return iri.rsplit("/", 1)[-1]


def _is_inside_unit(ancestor_segments: list[str]) -> bool:
    return any(segment.startswith(UNIT_SEGMENTS) for segment in ancestor_segments)


def _count_starting_with(segments: list[str], prefix: str) -> int:
    return sum(1 for segment in segments if segment.startswith(prefix))
