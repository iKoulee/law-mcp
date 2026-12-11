"""Datové typy e-Sbírky: znění aktu, fragment stromu znění a chunk."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from chunk import Chunk
from law_model import Act, ActVersion, Division, UnitKind

IRI_BASE = "https://opendata.eselpoint.gov.cz/esel-esb/"
ELI_BASE = IRI_BASE + "eli/"
SOURCE_SYSTEM = "esbirka"
JURISDICTION = "cz"

# Vyhlášené znění (text, jak vyšel ve Sbírce) má v IRI místo data nuly.
PROMULGATED_VERSION_SUFFIX = "/0000-00-00"

FOOTNOTES_HEADING = "Poznámky pod čarou:"

type HierKey = tuple[tuple[int, ...], ...]


def eli_id(iri: str) -> str:
    """IRI aktu, znění nebo uzlu → identifikátor nezávislý na adrese e-Sbírky.

    'https://…/esel-esb/eli/cz/sb/2012/89' → 'cz/sb/2012/89'
    """
    return iri.removeprefix(ELI_BASE)


def act_iri(act: str) -> str:
    """'sb/2012/89' → IRI aktu v e-Sbírce."""
    return f"{ELI_BASE}{JURISDICTION}/{act}"


def describe_act(act: str, citation: str, title: str) -> Act:
    """Akt e-Sbírky popsaný nezávisle na zdroji: sbírka, rok a číslo z jeho klíče."""
    iri = act_iri(act)
    collection, year, number = act.split("/")
    return Act(
        act_id=eli_id(iri),
        source_system=SOURCE_SYSTEM,
        source_key=act,
        source_iri=iri,
        jurisdiction=JURISDICTION,
        collection=collection,
        year=int(year),
        number=number,
        citation=citation,
        title=title,
    )


@dataclass(frozen=True)
class Version:
    """Jedno znění právního aktu."""

    iri: str
    valid_from: str  # ISO datum; vyhlášené znění má "0000-00-00"
    valid_to: str | None  # None = bez omezení

    @property
    def is_promulgated(self) -> bool:
        return self.iri.endswith(PROMULGATED_VERSION_SUFFIX)

    def is_effective_on(self, day: date) -> bool:
        iso = day.isoformat()
        return self.valid_from <= iso and (self.valid_to is None or iso <= self.valid_to)


def act_version(version: Version, retrieved_on: date) -> ActVersion:
    """Znění e-Sbírky popsané nezávisle na zdroji."""
    version_id = eli_id(version.iri)
    return ActVersion(
        version_id=version_id,
        act_id=version_id.rsplit("/", 1)[0],
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        is_promulgated=version.is_promulgated,
        source_iri=version.iri,
        retrieved_on=retrieved_on.isoformat(),
    )


@dataclass(frozen=True)
class Fragment:
    """Uzel stromu fragmentů jednoho znění."""

    path: str  # část IRI za zněním, např. "/dokument/norma/cast_1/par_6"
    key: HierKey  # pozice ve stromu, řadí se podle ní
    kind: str  # typ fragmentu z číselníku (Paragraf, Odstavec_Dc…)
    fragment_id: int  # ID textu; nezměněný text má stejné ID napříč zněními
    citation: str  # "§ 6 odst. 1", prázdné u nadpisů a virtuálních uzlů
    text: str  # očištěný text
    footnote_refs: tuple[str, ...] = ()  # čísla poznámek pod čarou, na které text odkazuje
    header_lines: int = 0  # úvodní řádky textu, které tvoří záhlaví tabulky

    @property
    def depth(self) -> int:
        return len(self.key)

    def is_descendant_of(self, other: Fragment) -> bool:
        return self.depth > other.depth and self.key[: other.depth] == other.key

    def with_text(self, text: str) -> Fragment:
        return replace(self, text=text)


@dataclass(frozen=True)
class Unit:
    """Část znění, ze které vzniká chunk: paragraf, článek, preambule nebo příloha."""

    unit: UnitKind
    label: str
    anchor: Fragment  # fragment, který jednotku identifikuje (ID, ELI, citace)
    number: str
    heading: str
    group_heading: str
    breadcrumb: str
    content: list[Fragment]  # fragmenty, jejichž text tvoří text chunku
    members: list[Fragment]  # všechny fragmenty jednotky (kvůli poznámkám pod čarou)
    divisions: tuple[Division, ...] = ()  # strukturní předci od nejvyššího
    corrections: tuple[str, ...] = ()  # ID oprav, které se na jednotku uplatnily


@dataclass
class EsbirkaChunk(Chunk):
    """Chunk rozšířený o identifikaci v e-Sbírce."""

    eli: str = ""  # ELI paragrafu v konkrétním znění
    act: str = ""  # "sb/2012/89"
    citation: str = ""  # "§ 6"
    group_heading: str = ""  # skupinový nadpis nad paragrafem
    divisions: list[Division] = field(default_factory=list)  # strukturní předci od nejvyššího
    valid_from: str = ""
    valid_to: str | None = None
    fragment_ids: list[int] = field(default_factory=list)
    content_hash: str = ""  # otisk embed textu — mění se jen při změně obsahu
    footnotes: list[str] = field(default_factory=list)  # texty odkazovaných poznámek pod čarou
    unit: str = ""  # druh jednotky: paragraf, clanek, preambule, priloha
    label: str = ""  # označení jednotky v textu: "§ 6", "Čl. 5", "Příloha č. 2"
    part: int = 1  # pořadí části dlouhé jednotky rozdělené po odstavcích
    part_count: int = 1
    corrections: list[str] = field(default_factory=list)  # ID uplatněných oprav dat

    def embed_header(self) -> str:
        """Řádky embed textu před textem jednotky: hierarchie, skupinový nadpis, označení."""
        lines: list[str] = []
        if self.breadcrumb:
            lines.append(self.breadcrumb)
        if self.group_heading:
            lines.append(self.group_heading)
        label = self.label
        if self.heading:
            label += f" – {self.heading}"
        lines.append(label)
        return "\n".join(lines)

    def to_embed_text(self) -> str:
        lines = [self.embed_header(), self.text]
        if self.footnotes:
            lines.append(FOOTNOTES_HEADING)
            lines.extend(self.footnotes)
        return "\n".join(lines)
