"""Datový model právních předpisů nezávislý na zdroji: akt, jeho znění a druhy jednotek.

Identifikátory (`act_id`, `version_id`) přiděluje modul zdroje a jinde se
s nimi zachází jako s neprůhlednými řetězci.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from embedding import EmbeddingProfile

# Verze schématu databáze, tedy tabulky chunků a metadat. Verze 1 je tabulka bez manifestu,
# verze 2 má manifest jen se jménem modelu a dimenzí, verze 3 s celým profilem modelu,
# verze 4 název aktu, aliasy aktů a členění znění, verze 5 termy pro fulltextový index
# a katalog všech aktů zdroje s jejich novelami.
SCHEMA_VERSION = 5

_UNIT_REF_SEPARATOR = ":"
_UNIT_REF_PARTS = 3


class UnitKind(StrEnum):
    """Druh jednotky znění, ze které vzniká chunk."""

    PARAGRAPH = "paragraf"
    ARTICLE = "clanek"
    PREAMBLE = "preambule"
    ATTACHMENT = "priloha"
    RECITAL = "oduvodneni"  # bod odůvodnění aktu EU
    WHOLE_TEXT = "cely_text"  # text znění bez paragrafů, článků a příloh (sdělení, smlouva)
    POINT = "bod"  # číslovaný bod kapitoly textu bez článků: „1.1.3“ v ADR


@dataclass(frozen=True)
class Act:
    """Právní akt, jak ho vede zdroj, ze kterého pochází."""

    act_id: str  # "cz/sb/2012/89"
    source_system: str  # "esbirka"
    source_key: str  # klíč aktu ve zdroji: "sb/2012/89", u EUR-Lex CELEX
    source_iri: str
    jurisdiction: str  # "cz", "eu"
    collection: str | None  # "sb", "sm"; zdroj bez sbírek nemá žádnou
    year: int | None
    number: str | None
    citation: str  # "89/2012 Sb."
    title: str  # "Zákon občanský zákoník"; prázdný, když ho zdroj nevede


@dataclass(frozen=True)
class ActVersion:
    """Jedno znění aktu a den, kdy bylo ze zdroje staženo."""

    version_id: str  # "cz/sb/2012/89/2026-01-01"
    act_id: str
    valid_from: str  # ISO datum
    valid_to: str | None  # None = bez omezení
    is_promulgated: bool  # text, jak byl vyhlášen, ne konsolidované znění
    source_iri: str
    retrieved_on: str  # ISO datum

    def is_effective_on(self, day: date) -> bool:
        iso = day.isoformat()
        return self.valid_from <= iso and (self.valid_to is None or iso <= self.valid_to)


def effective_version(versions: Iterable[ActVersion], day: date) -> ActVersion | None:
    """Znění účinné k danému dni; None, když žádné není.

    Vyhlášený text platí, jen když není účinné žádné konsolidované znění.
    """
    effective = [version for version in versions if version.is_effective_on(day)]
    if not effective:
        return None
    return max(effective, key=lambda version: (not version.is_promulgated, version.valid_from))


@dataclass(frozen=True)
class Division:
    """Prvek členění znění, pod kterým jednotky leží: část, hlava, díl, oddíl…"""

    path: str  # cesta uzlu ve znění: "/dokument/norma/cast_1"; ve znění jedinečná
    label: str  # "ČÁST PRVNÍ"; prázdné u prvku bez označení (text smlouvy v příloze)
    heading: str  # "OBECNÁ ČÁST"; prázdný u prvku bez názvu

    @property
    def title(self) -> str:
        """Označení s názvem, jak je prvek uveden v textu: 'ČÁST PRVNÍ OBECNÁ ČÁST'."""
        return f"{self.label} {self.heading}".strip()


@dataclass(frozen=True)
class OutlineEntry:
    """Prvek členění jednoho znění a rozsah jednotek, které pod něj patří."""

    division: Division
    depth: int  # 1 = nejvyšší úroveň členění
    first_unit: str  # označení první jednotky: "§ 1721"
    last_unit: str  # označení poslední jednotky: "§ 3014"
    unit_count: int  # počet jednotek; části rozdělené jednotky se počítají jednou


@dataclass(frozen=True)
class UnitRef:
    """Odkaz na jednotku aktu bez ohledu na znění a na dělení jednotky na části."""

    act_id: str
    unit: UnitKind
    number: str  # "3080", "10a"

    @classmethod
    def parse(cls, entry: str) -> UnitRef:
        """'cz/sb/2012/89:paragraf:3080' → odkaz na § 3080 občanského zákoníku."""
        parts = entry.split(_UNIT_REF_SEPARATOR)
        if len(parts) != _UNIT_REF_PARTS:
            raise ValueError(f"Jednotka {entry!r} nemá tvar AKT:JEDNOTKA:ČÍSLO.")
        act_id, unit, number = parts
        if unit not in UnitKind:
            kinds = ", ".join(UnitKind)
            raise ValueError(f"Neznámý druh jednotky {unit!r}, známé jsou: {kinds}.")
        return cls(act_id=act_id, unit=UnitKind(unit), number=number)

    def __str__(self) -> str:
        return _UNIT_REF_SEPARATOR.join((self.act_id, self.unit, self.number))


@dataclass(frozen=True)
class Amendment:
    """Akt, který změnil jiný akt; jeho změna nabyla účinnosti v daný den.

    Den je začátek účinnosti znění, které změnou vzniklo.
    """

    amending_act_id: str
    amended_act_id: str
    effective_from: str  # ISO datum


@dataclass(frozen=True)
class Repeal:
    """Den, od kterého je akt zrušen; jeho poslední znění končí den předtím."""

    act_id: str
    repealed_on: str  # ISO datum


@dataclass(frozen=True)
class Correction:
    """Oprava textu aktu vyhlášená v daný den (corrigendum aktu EU).

    Oprava platí zpětně: opravuje text od jeho vyhlášení, neplatí až ode dne,
    kdy byla vyhlášena.
    """

    act_id: str
    published_on: str  # ISO datum
    source_key: str  # klíč opravy ve zdroji, u EUR-Lex CELEX: "32024R1689R(03)"
    source_iri: str


class ApplicationKind(StrEnum):
    """Co se v daný den začne použít: akt, jeho část, nebo předpisy k provedení směrnice."""

    ACT = "akt"
    PART = "cast"
    TRANSPOSITION_ADOPTION = "prijeti_provedeni"  # státy přijmou předpisy k provedení do dne
    TRANSPOSITION_APPLICATION = "pouziti_provedeni"  # státy je použijí ode dne


@dataclass(frozen=True)
class ApplicationDay:
    """Den, od kterého se akt nebo jeho část použije, když se liší od vstupu v platnost."""

    act_id: str
    day: str  # ISO datum
    kind: ApplicationKind
    provision: (
        str  # ustanovení, které den stanoví: "čl. 113 písm. a)"; prázdné, když ho zdroj neuvádí
    )


class UnitChangeKind(StrEnum):
    """Co novela s jednotkou udělala."""

    INSERTED = "vlozena"
    AMENDED = "zmenena"
    REPEALED = "zrusena"
    CORRECTED = "opravena"  # oprava chyby v textu, ne změna obsahu


@dataclass(frozen=True)
class UnitChange:
    """Změna jednotky aktu (paragrafu, článku, přílohy), která nabyla účinnosti v daný den.

    Jednotka se jmenuje druhem a číslem, jak je nese chunk, bez vazby na znění.
    """

    act_id: str
    unit: UnitKind
    number: str
    effective_from: str  # ISO datum
    amending_act_id: str
    kind: UnitChangeKind


class ReferenceKind(StrEnum):
    """Co odkaz jednotky na jiné ustanovení nebo akt znamená."""

    REFERENCE = "odkaz"
    IMPLEMENTING = "provadeci"  # cílem je prováděcí předpis jednotky


@dataclass(frozen=True)
class Reference:
    """Odkaz jednotky znění na jednotku nebo celý akt.

    Zdrojová jednotka leží ve znění, které odkaz nese; cíl se jmenuje aktem
    a jednotkou bez vazby na znění. Cíl celého aktu jednotku nemá. Citace je
    text odkazu ve zdroji, podle kterého jde cíl poznat i bez katalogu.
    """

    unit: UnitKind
    number: str
    target_act_id: str
    target_unit: UnitKind | None
    target_number: str | None
    kind: ReferenceKind
    citation: str


@dataclass(frozen=True)
class VersionReference:
    """Odkaz a znění, které ho nese."""

    version_id: str
    reference: Reference


@dataclass(frozen=True)
class Manifest:
    """Čím a v jakém schématu databáze vznikla; s jiným modelem ji nelze doplňovat ani číst."""

    schema_version: int
    embedding: EmbeddingProfile
    analyzer: str  # analýza textu, ze které vznikly termy fulltextového indexu
