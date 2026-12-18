"""
Chunker právních aktů z otevřených dat e-Sbírky (SPARQL endpoint) — prototyp.

Zdroj: https://opendata.eselpoint.gov.cz/sparql (bez registrace).

e-Sbírka ukládá každé znění aktu jako strom fragmentů (část, hlava, díl,
paragraf, článek, odstavec, písmeno, bod…). Chunker stáhne celý strom jednoho
znění jedním dotazem a složí z něj jeden chunk na jednotku — společný typ
`chunk.Chunk`, rozšířený o identifikaci v e-Sbírce.

Stahování obstarává `esbirka_catalog.EsbirkaCatalog`, tento modul jen skládá
chunky a obsahuje CLI.

Pravidla skládání:
  Jednotka     = Paragraf nebo Clanek + všichni potomci v pořadí dokumentu;
                 souvislá řada fragmentů Preambule; Block_Priloha bez článků
  Nadpis §     = Nadpis_pod, který je přímým potomkem paragrafu nebo článku
  Nadpis přílohy = nadpis přímo pod Hlavicka_priloha, označení z Hlavicka_priloha
  Poznámky     = texty PPC, na které jednotka odkazuje
  Členění      = strukturní předci (Cast, Hlava, Dil, Oddil, Pododdil, Block_Priloha_Norma)
                 s cestou uzlu, označením a názvem: Nadpis_pod (u smlouvy všechny její Nadpis)
  Breadcrumb   = označení a názvy členění spojené „ > “
  Skupinový nadpis = Nadpis_nad před paragrafem; platí do dalšího nadpisu
                     nebo do konce nadřazeného strukturního prvku
  ID chunku    = znění + cesta uzlu, který jednotku identifikuje (ELI bez „/eli/“);
                 části rozdělené jednotky mají navíc „#k“

Použití:
  uv run python src/chunker_esbirka.py sb/2012/89 \
      --output oz_chunks.json
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path

from chunk import DuplicateChunkIdError, breadcrumb, require_unique_ids
from chunk_file import ChunkFile, chunk_records, write_chunk_file
from esbirka_catalog import SPARQL_ENDPOINT, EsbirkaCatalog, pick_version
from esbirka_corrections import (
    Correction,
    CorrectionError,
    Outcome,
    Status,
    TomlCorrections,
    apply_corrections,
    review_corrections,
)
from esbirka_fragments import CatalogError
from esbirka_model import EsbirkaChunk, Fragment, HierKey, Unit, Version, act_version, eli_id
from law_model import Act, Division, UnitKind
from sparql_client import HttpSparqlClient
from unit_splitting import MAX_CHUNK_CHARS, PlannedPart, chunk_parts, part_id

# Block_Priloha_Norma je příloha s vlastní normou (text mezinárodní smlouvy ve sdělení).
_NORM_ATTACHMENT = "Block_Priloha_Norma"
_CHAPTER = "Kapitola"
_STRUCTURAL_TYPES = frozenset(
    {"Cast", "Hlava", "Dil", "Oddil", "Pododdil", _CHAPTER, _NORM_ATTACHMENT}
)
_HEADING_BELOW = "Nadpis_pod"
_HEADING_ABOVE = "Nadpis_nad"
_TITLE = "Nadpis"
# Název přílohy je nadpis přímo pod hlavičkou; hlouběji vnořené nadpisy (tabulek) jsou text.
_ATTACHMENT_TITLES = frozenset({_TITLE, _HEADING_ABOVE, _HEADING_BELOW})
_PREAMBLE = "Preambule"
# Příloha; „rozvolněná“ má záhlaví a text pod svým záhlavím (sdělení ke smlouvám od roku 2023).
_ATTACHMENTS = frozenset({"Block_Priloha", "Block_Priloha_Rozvolnena"})
_ATTACHMENT_HEADER = "Hlavicka_priloha"
_ATTACHMENT_PATH_MARKER = "priloha_"
_FOOTNOTE = "PPC"
_FOOTNOTE_PATH_MARKER = "ppc_"
# Záhlaví aktu (číslo, druh, autor, datum, název) a podpisy; celý text je nenese.
_TITLE_BLOCK = frozenset(
    {"Prefix_Number", "Prefix_Type", "Prefix_Author", "Prefix_Date", "Prefix_Title"}
)
_SIGNATURES = frozenset({"Postfix", "Postfix_Head"})
# Uvozovací věta: text, ale sama o sobě ne celý text (starý zákon bez textu v datech).
_INTRODUCTION = "Prefix"

# Opravy dat se verzují s kódem: <repozitář>/corrections/<akt>.toml.
DEFAULT_CORRECTIONS_DIR = Path(__file__).resolve().parent.parent / "corrections"
_ELI_PREFIX = "/eli/"


@dataclass(frozen=True)
class ArticleKind:
    """Druh článkované jednotky: paragraf nebo článek."""

    unit: UnitKind
    symbol: str  # označení v textu
    path_marker: str  # poslední část cesty, když číslo chybí v textu
    number_pattern: re.Pattern[str]


_ARTICLE = ArticleKind(
    UnitKind.ARTICLE,
    "Čl.",
    "cl_",
    re.compile(r"(?:Čl\.|Článek|ČLÁNEK)\s*(\d+[a-z]*|[IVXLCDM]+)\b"),
)
_ARTICLE_KINDS = {
    "Paragraf": ArticleKind(UnitKind.PARAGRAPH, "§", "par_", re.compile(r"§\s*(\d+[a-z]*)")),
    "Clanek": _ARTICLE,
    "ClanekMS": _ARTICLE,  # článek smlouvy ve sdělení k ní („ČLÁNEK 1“)
}
# Číslovaný bod kapitoly („1.1.3 Vynětí z platnosti“) v textu členěném bez článků (ADR, RID).
_POINT = "Bod_Dd"
_POINT_NUMBER = re.compile(r"(\d+(?:\.\d+)+)(?:\s+|$)")
_POINT_LABEL = "Bod"
_PREAMBLE_LABEL = "Preambule"
_WHOLE_TEXT_LABEL = "Celý text"
_ATTACHMENT_LABEL = "Příloha č."


@dataclass(frozen=True)
class ChunkContext:
    """Údaje společné všem chunkům jednoho znění."""

    version: Version
    act: str
    source: str
    max_chars: int


class _Tree:
    """Fragmenty jednoho znění v pořadí dokumentu s rychlým přístupem ke stromu."""

    def __init__(self, fragments: list[Fragment]) -> None:
        self.fragments = fragments
        self._by_key = {f.key: f for f in fragments}
        self._headers = _treaty_headers(fragments, self._by_key)
        self._names = _structural_names(fragments, self._by_key, self._headers)

    def subtree_end(self, start: int, root: Fragment) -> int:
        """Index prvního fragmentu od `start`, který už není potomkem `root`."""
        end = start
        while end < len(self.fragments) and self.fragments[end].is_descendant_of(root):
            end += 1
        return end

    def parent(self, fragment: Fragment) -> Fragment | None:
        return self._by_key.get(fragment.key[:-1])

    def divisions(self, fragment: Fragment) -> tuple[Division, ...]:
        """Strukturní předci fragmentu od nejvyššího, s označením a názvem."""
        divisions: list[Division] = []
        for depth in range(1, fragment.depth):
            ancestor = self._by_key.get(fragment.key[:depth])
            if ancestor is None or ancestor.kind not in _STRUCTURAL_TYPES:
                continue
            name = self._names.get(ancestor.key, "")
            header = self._headers.get(ancestor.key)
            label = ancestor.text or (header.text if header is not None else "")
            divisions.append(Division(path=ancestor.path, label=label, heading=name))
        return tuple(divisions)


# ---------------------------------------------------------------------------
# Skládání chunků
# ---------------------------------------------------------------------------


def build_chunks(
    fragments: list[Fragment],
    version: Version,
    act: str,
    source: str,
    max_chars: int = MAX_CHUNK_CHARS,
    corrections: Sequence[Correction] = (),
) -> list[EsbirkaChunk]:
    """Složí z fragmentů seřazených v pořadí dokumentu chunky po jednotkách.

    Jednotkou je paragraf, článek, preambule a příloha, která neobsahuje články.
    Znění bez nich je jednou jednotkou celého textu.
    Opravy se uplatní na složené jednotky, před jejich dělením.
    Jednotka, jejíž záhlaví a text by přesáhly `max_chars`, se rozdělí na části po odstavcích.
    Poznámky pod čarou se do limitu nepočítají, takže embed text může být delší.
    """
    context = ChunkContext(version=version, act=act, source=source, max_chars=max_chars)
    footnotes = _footnote_texts(fragments)
    units = apply_corrections(_units(_Tree(fragments)), corrections)
    chunks = [chunk for unit in units for chunk in _make_chunks(unit, footnotes, context)]
    require_unique_ids(chunks)
    return chunks


def version_source(act: str, version: Version) -> str:
    """Zdroj chunků znění, jak ho nese pole `source`: 'e-Sbírka sb/2012/89/2026-01-01'."""
    return f"e-Sbírka {act}/{version.valid_from}"


def chunk_file(
    act: Act, version: Version, chunks: list[EsbirkaChunk], retrieved_on: date
) -> ChunkFile:
    """Soubor chunků jednoho znění; každý chunk nese i svůj embed text."""
    return ChunkFile(
        act=act,
        version=act_version(version, retrieved_on),
        chunks=chunk_records(chunks),
    )


def _units(tree: _Tree) -> list[Unit]:
    fragments = tree.fragments
    units: list[Unit] = []
    headed_numbers = {_header_number(f) for f in fragments if f.kind == _ATTACHMENT_HEADER}
    group_heading = ""
    group_scope: HierKey = ()

    i = 0
    while i < len(fragments):
        frag = fragments[i]
        i += 1

        if frag.kind == _HEADING_ABOVE:
            group_heading, group_scope = frag.text, frag.key[:-1]
            continue
        if frag.kind in _STRUCTURAL_TYPES:
            group_heading = ""
            continue
        if frag.kind == _PREAMBLE:
            end = _first_nested_unit(tree, i, _preamble_end(tree, i, frag))
            units.append(_preamble_unit(tree, fragments[i - 1 : end]))
            i = end
            continue
        if frag.kind in _ATTACHMENTS:
            end = tree.subtree_end(i, frag)
            body = fragments[i:end]
            if any(f.kind in _ARTICLE_KINDS for f in body):
                continue  # příloha s články je jen obal, chunky dají její články
            attachments = [unit.number for unit in units if unit.unit is UnitKind.ATTACHMENT]
            number = _free_number(len(attachments) + 1, headed_numbers | set(attachments))
            units.append(_attachment_unit(frag, body, number))
            i = end
            continue
        point_number = _point_number(tree, frag)
        if point_number is not None:
            end = tree.subtree_end(i, frag)
            units.append(_point_unit(tree, frag, fragments[i:end], point_number))
            i = end
            continue
        if frag.kind not in _ARTICLE_KINDS:
            continue

        end = tree.subtree_end(i, frag)
        body = fragments[i:end]
        i = end

        own_heading = next(
            (f.text for f in body if f.kind == _HEADING_BELOW and f.depth == frag.depth + 1),
            "",
        )
        if own_heading or frag.key[:-1] != group_scope:
            group_heading = ""
        units.append(_article_unit(tree, frag, body, own_heading, group_heading))
        if own_heading:
            # e-Sbírka vede jako vlastní nadpis i nadpis, který věcně patří
            # i k dalším paragrafům bez nadpisu (OZ „Sídlo“ nad § 136 a § 137).
            group_heading, group_scope = own_heading, frag.key[:-1]
    return units or _whole_text_units(tree)


def _article_unit(
    tree: _Tree, article: Fragment, body: list[Fragment], heading: str, group_heading: str
) -> Unit:
    kind = _ARTICLE_KINDS[article.kind]
    match = kind.number_pattern.search(article.text)
    number = match.group(1) if match else article.path.rsplit(kind.path_marker, 1)[-1]
    divisions = tree.divisions(article)
    return Unit(
        unit=kind.unit,
        label=f"{kind.symbol} {number}",
        anchor=article,
        number=number,
        heading=heading,
        group_heading=group_heading,
        breadcrumb=breadcrumb(divisions),
        content=[f for f in body if f.kind != _HEADING_BELOW and f.text],
        members=[article, *body],
        divisions=divisions,
    )


def _point_number(tree: _Tree, frag: Fragment) -> re.Match[str] | None:
    """Číslo na začátku bodu přímo pod kapitolou; None u jiného fragmentu."""
    parent = tree.parent(frag)
    if frag.kind != _POINT or parent is None or parent.kind != _CHAPTER:
        return None
    return _POINT_NUMBER.match(frag.text)


def _point_unit(
    tree: _Tree, point: Fragment, body: list[Fragment], number_match: re.Match[str]
) -> Unit:
    """Bod kapitoly: číslo a název z jeho textu, text z vnořených bodů a odstavců."""
    number = number_match.group(1)
    divisions = tree.divisions(point)
    return Unit(
        unit=UnitKind.POINT,
        label=f"{_POINT_LABEL} {number}",
        anchor=point,
        number=number,
        heading=point.text[number_match.end() :],
        group_heading="",
        breadcrumb=breadcrumb(divisions),
        content=[f for f in body if f.text],
        members=[point, *body],
        divisions=divisions,
    )


def _preamble_end(tree: _Tree, start: int, first: Fragment) -> int:
    """Konec souvislé řady sourozenců typu Preambule (včetně jejich potomků)."""
    end = tree.subtree_end(start, first)
    while end < len(tree.fragments):
        sibling = tree.fragments[end]
        if sibling.kind != _PREAMBLE or sibling.key[:-1] != first.key[:-1]:
            break
        end = tree.subtree_end(end + 1, sibling)
    return end


def _first_nested_unit(tree: _Tree, start: int, end: int) -> int:
    """Index prvního fragmentu mezi `start` a `end`, kterým začíná jednotka, jinak `end`.

    e-Sbírka vnořuje články smlouvy i s oddíly pod poslední fragment preambule;
    preambule končí před nimi a články jsou jednotkami samy. Prvek členění bez
    jednotek (kapitola s nečíslovanými body) zůstává textem preambule.
    """
    fragments = tree.fragments
    for index in range(start, end):
        fragment = fragments[index]
        if _starts_unit(tree, fragment):
            return index
        if fragment.kind in _STRUCTURAL_TYPES and any(
            _starts_unit(tree, nested)
            for nested in fragments[index + 1 : tree.subtree_end(index + 1, fragment)]
        ):
            return index
    return end


def _starts_unit(tree: _Tree, fragment: Fragment) -> bool:
    return fragment.kind in _ARTICLE_KINDS or _point_number(tree, fragment) is not None


def _whole_text_units(tree: _Tree) -> list[Unit]:
    """Jednotka celého textu znění bez paragrafů, článků, příloh a preambule.

    Nese text bez záhlaví aktu, podpisů a poznámek pod čarou; znění, které má
    jen uvozovací větu nebo označení částí, ji nemá.
    """
    content = [
        fragment
        for fragment in tree.fragments
        if fragment.text
        and fragment.kind not in _TITLE_BLOCK
        and fragment.kind not in _SIGNATURES
        and fragment.kind != _FOOTNOTE
    ]
    if all(
        fragment.kind == _INTRODUCTION or fragment.kind in _STRUCTURAL_TYPES for fragment in content
    ):
        return []
    return [
        Unit(
            unit=UnitKind.WHOLE_TEXT,
            label=_WHOLE_TEXT_LABEL,
            anchor=tree.fragments[0],
            number=UnitKind.WHOLE_TEXT.value,
            heading="",
            group_heading="",
            breadcrumb="",
            content=content,
            members=tree.fragments,
        )
    ]


def _preamble_unit(tree: _Tree, members: list[Fragment]) -> Unit:
    divisions = tree.divisions(members[0])
    return Unit(
        unit=UnitKind.PREAMBLE,
        label=_PREAMBLE_LABEL,
        anchor=members[0],
        number=UnitKind.PREAMBLE.value,
        heading="",
        group_heading="",
        breadcrumb=breadcrumb(divisions),
        content=[f for f in members if f.text],
        members=members,
        divisions=divisions,
    )


def _free_number(order: int, numbered: set[str]) -> str:
    """Číslo přílohy bez záhlaví: její pořadí mezi přílohami, nebo první vyšší, které nenese jiná.

    Pořadí čte dotaz „příloha“ (číslo 1); číslo z cizího záhlaví by dalo jednomu
    označení dvě přílohy.
    """
    number = order
    while str(number) in numbered:
        number += 1
    return str(number)


def _header_number(header: Fragment) -> str:
    return header.path.rsplit(_ATTACHMENT_PATH_MARKER, 1)[-1]


def _attachment_unit(block: Fragment, body: list[Fragment], unheaded_number: str) -> Unit:
    """Příloha pojmenovaná svým záhlavím; příloha bez záhlaví dostane `unheaded_number`."""
    header = next((f for f in body if f.kind == _ATTACHMENT_HEADER), None)
    anchor = header or block
    title = next(
        (f for f in body if f.kind in _ATTACHMENT_TITLES and f.depth == anchor.depth + 1), None
    )
    number = _header_number(header) if header is not None else unheaded_number
    return Unit(
        unit=UnitKind.ATTACHMENT,
        label=f"{_ATTACHMENT_LABEL} {number}",
        anchor=anchor,
        number=number,
        heading=title.text if title is not None else "",
        group_heading="",
        breadcrumb="",
        content=[f for f in body if f.text and f is not header and f is not title],
        members=[block, *body],
    )


def _footnote_texts(fragments: list[Fragment]) -> dict[str, str]:
    """Číslo poznámky pod čarou (z cesty `…/ppc_N`) → její text."""
    return {
        f.path.rsplit(_FOOTNOTE_PATH_MARKER, 1)[-1]: f.text
        for f in fragments
        if f.kind == _FOOTNOTE
    }


def _referenced_footnotes(fragments: list[Fragment], footnotes: dict[str, str]) -> list[str]:
    """Texty poznámek, na které fragmenty odkazují — každá jednou, v pořadí prvního odkazu."""
    numbers = dict.fromkeys(ref for f in fragments for ref in f.footnote_refs)
    return [footnotes[number] for number in numbers if number in footnotes]


def _treaty_headers(
    fragments: list[Fragment], by_key: dict[HierKey, Fragment]
) -> dict[HierKey, Fragment]:
    """Záhlaví přílohy („PŘÍLOHA A“), které je prvním potomkem přílohy s normou."""
    headers: dict[HierKey, Fragment] = {}
    for frag in fragments:
        parent = by_key.get(frag.key[:-1])
        if (
            frag.kind == _ATTACHMENT_HEADER
            and parent is not None
            and parent.kind == _NORM_ATTACHMENT
        ):
            headers.setdefault(parent.key, frag)
    return headers


def _structural_names(
    fragments: list[Fragment],
    by_key: dict[HierKey, Fragment],
    headers: dict[HierKey, Fragment],
) -> dict[HierKey, str]:
    """Název strukturního prvku = jeho první přímý potomek typu Nadpis_pod.

    Příloha s normou (smlouva) nemá Nadpis_pod, jejím názvem jsou všechny
    přímé potomky typu Nadpis za sebou; bez nich nadpisy pod jejím záhlavím.
    """
    names: dict[HierKey, str] = {}
    titles: dict[HierKey, list[str]] = {}
    header_titles: dict[HierKey, list[str]] = {}
    owners = {header.key: owner for owner, header in headers.items()}
    for frag in fragments:
        parent_key = frag.key[:-1]
        if frag.kind == _TITLE and parent_key in owners:
            header_titles.setdefault(owners[parent_key], []).append(frag.text)
        parent = by_key.get(parent_key)
        if parent is None or parent.kind not in _STRUCTURAL_TYPES:
            continue
        if frag.kind == _HEADING_BELOW and parent_key not in names:
            names[parent_key] = frag.text
        if frag.kind == _TITLE:
            titles.setdefault(parent_key, []).append(frag.text)
    for key, lines in [*titles.items(), *header_titles.items()]:
        names.setdefault(key, " ".join(lines))
    return names


def _make_chunks(
    unit: Unit, footnotes: dict[str, str], context: ChunkContext
) -> list[EsbirkaChunk]:
    return chunk_parts(
        PlannedPart.whole(unit.content, unit.members),
        context.max_chars,
        partial(_make_chunk, unit, footnotes=footnotes, context=context),
    )


def _make_chunk(
    unit: Unit, part: PlannedPart[Fragment], footnotes: dict[str, str], context: ChunkContext
) -> EsbirkaChunk:
    version = context.version
    unit_id = eli_id(version.iri) + unit.anchor.path
    return EsbirkaChunk(
        id=part_id(unit_id, part),
        number=unit.number,
        heading=unit.heading,
        text="\n".join(f.text for f in part.content),
        breadcrumb=unit.breadcrumb,
        source=context.source,
        eli=_ELI_PREFIX + unit_id,
        act=context.act,
        citation=unit.anchor.citation,
        group_heading=unit.group_heading,
        divisions=list(unit.divisions),
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        fragment_ids=list(
            dict.fromkeys([unit.anchor.fragment_id, *(f.fragment_id for f in part.content)])
        ),
        footnotes=_referenced_footnotes(part.members, footnotes),
        unit=unit.unit.value,
        label=unit.label,
        part=part.number,
        part_count=part.count,
        corrections=list(unit.corrections),
    ).sealed()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def report_corrections(outcomes: Sequence[Outcome]) -> None:
    """Vypíše počet uplatněných oprav a varování ke každé, která se neuplatnila."""
    if not outcomes:
        return
    applied = sum(1 for outcome in outcomes if outcome.status is Status.APPLIED)
    print(f"Uplatněné opravy: {applied} z {len(outcomes)}")
    for outcome in outcomes:
        if outcome.status is Status.APPLIED:
            continue
        correction = outcome.correction
        print(
            f"Varování: oprava {correction.id} ({correction.target}) se neuplatnila: "
            f"{_not_applied_reason(outcome)}.",
            file=sys.stderr,
        )


def _not_applied_reason(outcome: Outcome) -> str:
    if outcome.status is Status.MISSING:
        return "cíl ve znění není"
    if outcome.status is Status.AMBIGUOUS:
        return "označení cíle má víc jednotek"
    expected = outcome.correction.expect.group_heading
    return f"cíl má skupinový nadpis „{outcome.found}“, oprava očekává „{expected}“"


def main(
    argv: Sequence[str] | None = None,
    catalog: EsbirkaCatalog | None = None,
    today: date | None = None,
) -> None:
    today = today or date.today()
    ap = argparse.ArgumentParser(
        description="Stáhni znění aktu z otevřených dat e-Sbírky a rozděl ho na JSON chunky."
    )
    ap.add_argument("act", help="Akt ve tvaru sbírka/rok/číslo, např. sb/2012/89")
    ap.add_argument(
        "--date",
        type=date.fromisoformat,
        default=today,
        help="Znění účinné k datu (výchozí: dnes)",
    )
    ap.add_argument(
        "--max-chars",
        type=int,
        default=MAX_CHUNK_CHARS,
        help=f"Delší jednotky rozděl na části po odstavcích (výchozí: {MAX_CHUNK_CHARS} znaků)",
    )
    ap.add_argument(
        "--corrections",
        type=Path,
        default=DEFAULT_CORRECTIONS_DIR,
        help="Adresář se soubory oprav dat <akt>.toml (výchozí: corrections/ v repozitáři)",
    )
    ap.add_argument("--output", "-o", type=Path, default=None)
    args = ap.parse_args(argv)
    catalog = catalog or EsbirkaCatalog(HttpSparqlClient(SPARQL_ENDPOINT))

    act_key = args.act.strip("/")
    try:
        corrections = TomlCorrections(args.corrections).for_act(act_key)
        act = catalog.act(act_key)
        versions = catalog.versions(act_key)
        version = pick_version(versions, args.date)
        fragments = catalog.fragments(version)
    except (CatalogError, CorrectionError) as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Akt: {act.citation} ({len(versions)} znění)")
    print(f"Znění: {version.valid_from} – {version.valid_to or 'bez omezení'}")
    print(f"Fragmentů: {len(fragments)}")

    try:
        chunks = build_chunks(
            fragments,
            version,
            act=act_key,
            source=version_source(act_key, version),
            max_chars=args.max_chars,
            corrections=corrections,
        )
    except DuplicateChunkIdError as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        sys.exit(1)
    if not chunks:
        print(
            f"Chyba: Z {len(fragments)} fragmentů znění nevznikl žádný chunk, "
            "výstup se nezapisuje.",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"Nalezeno §: {len(chunks)}")
    report_corrections(review_corrections(corrections, chunks))

    chars = [c.char_count for c in chunks]
    print(f"Průměr: {sum(chars) // len(chars)} znaků")
    longest = max(chunks, key=lambda c: c.char_count)
    print(f"Max: {longest.char_count} znaků ({longest.label})")
    with_heading = sum(1 for c in chunks if c.heading)
    print(f"S nadpisem: {with_heading} ({with_heading * 100 // len(chunks)} %)")
    with_group = sum(1 for c in chunks if c.group_heading)
    print(f"Se skupinovým nadpisem: {with_group}")

    out = args.output or Path(f"esbirka_{act_key.replace('/', '_')}_chunks.json")
    write_chunk_file(out, chunk_file(act, version, chunks, retrieved_on=today))
    print(f"Uloženo: {out}")


if __name__ == "__main__":
    main()
