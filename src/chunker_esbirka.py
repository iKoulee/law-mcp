"""
Chunker právních aktů z otevřených dat e-Sbírky (SPARQL endpoint) — prototyp.

Zdroj: https://opendata.eselpoint.gov.cz/sparql (bez registrace).

e-Sbírka ukládá každé znění aktu jako strom fragmentů (část, hlava, díl,
paragraf, odstavec, písmeno, bod…). Chunker stáhne celý strom jednoho znění
jedním dotazem a složí z něj jeden chunk na paragraf — stejný formát jako
chunker.py a chunker_html.py, rozšířený o identifikaci v e-Sbírce.

Stahování obstarává `esbirka_catalog.EsbirkaCatalog`, tento modul jen skládá
chunky a obsahuje CLI.

Pravidla skládání:
  Chunk        = fragment typu Paragraf + všichni jeho potomci v pořadí dokumentu
  Nadpis §     = Nadpis_pod, který je přímým potomkem paragrafu
  Breadcrumb   = strukturní předci (Cast, Hlava, Dil, Oddil, Pododdil) + jejich Nadpis_pod
  Skupinový nadpis = Nadpis_nad před paragrafem; platí do dalšího nadpisu
                     nebo do konce nadřazeného strukturního prvku

Použití:
  uv run python src/chunker_esbirka.py sb/2012/89 --prefix oz \
      --output docs/legal/chunked/esbirka_2012_89_chunks.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from pathlib import Path

from esbirka_catalog import EsbirkaCatalog, pick_version
from esbirka_model import IRI_BASE, EsbirkaChunk, Fragment, HierKey, Version
from esbirka_sparql import HttpSparqlClient

_STRUCTURAL_TYPES = frozenset({"Cast", "Hlava", "Dil", "Oddil", "Pododdil"})
_HEADING_BELOW = "Nadpis_pod"
_HEADING_ABOVE = "Nadpis_nad"
_PARAGRAPH = "Paragraf"
_FOOTNOTE = "PPC"
_FOOTNOTE_PATH_MARKER = "ppc_"

_PARA_NUMBER_RE = re.compile(r"§\s*(\d+[a-z]*)")

# ---------------------------------------------------------------------------
# Skládání chunků
# ---------------------------------------------------------------------------


def build_chunks(
    fragments: list[Fragment],
    version: Version,
    act: str,
    prefix: str,
    source: str,
) -> list[EsbirkaChunk]:
    """Složí z fragmentů seřazených v pořadí dokumentu jeden chunk na paragraf."""
    by_key = {f.key: f for f in fragments}
    names = _structural_names(fragments, by_key)
    footnotes = _footnote_texts(fragments)

    chunks: list[EsbirkaChunk] = []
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
        if frag.kind != _PARAGRAPH:
            continue

        end = i
        while end < len(fragments) and fragments[end].is_descendant_of(frag):
            end += 1
        body = fragments[i:end]
        i = end

        own_heading = next(
            (f.text for f in body if f.kind == _HEADING_BELOW and f.depth == frag.depth + 1),
            "",
        )
        if own_heading or frag.key[:-1] != group_scope:
            group_heading = ""

        chunks.append(
            _make_chunk(
                paragraph=frag,
                body=[f for f in body if f.kind != _HEADING_BELOW and f.text],
                heading=own_heading,
                group_heading=group_heading,
                footnotes=_referenced_footnotes([frag, *body], footnotes),
                breadcrumb=_breadcrumb(frag, by_key, names),
                version=version,
                act=act,
                prefix=prefix,
                source=source,
            )
        )
    return chunks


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


def _structural_names(
    fragments: list[Fragment], by_key: dict[HierKey, Fragment]
) -> dict[HierKey, str]:
    """Název strukturního prvku = jeho první přímý potomek typu Nadpis_pod."""
    names: dict[HierKey, str] = {}
    for frag in fragments:
        parent_key = frag.key[:-1]
        parent = by_key.get(parent_key)
        if (
            frag.kind == _HEADING_BELOW
            and parent is not None
            and parent.kind in _STRUCTURAL_TYPES
            and parent_key not in names
        ):
            names[parent_key] = frag.text
    return names


def _breadcrumb(
    paragraph: Fragment, by_key: dict[HierKey, Fragment], names: dict[HierKey, str]
) -> str:
    parts: list[str] = []
    for depth in range(1, paragraph.depth):
        ancestor = by_key.get(paragraph.key[:depth])
        if ancestor is None or ancestor.kind not in _STRUCTURAL_TYPES:
            continue
        name = names.get(ancestor.key, "")
        parts.append(f"{ancestor.text} {name}".strip())
    return " > ".join(parts)


def _make_chunk(
    *,
    paragraph: Fragment,
    body: list[Fragment],
    heading: str,
    group_heading: str,
    footnotes: list[str],
    breadcrumb: str,
    version: Version,
    act: str,
    prefix: str,
    source: str,
) -> EsbirkaChunk:
    match = _PARA_NUMBER_RE.search(paragraph.text)
    number = match.group(1) if match else paragraph.path.rsplit("par_", 1)[-1]
    chunk = EsbirkaChunk(
        id=f"{prefix}_§_{number}",
        number=number,
        heading=heading,
        text="\n".join(f.text for f in body),
        breadcrumb=breadcrumb,
        source=source,
        eli=version.iri.removeprefix(IRI_BASE.rstrip("/")) + paragraph.path,
        act=act,
        citation=paragraph.citation,
        group_heading=group_heading,
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        fragment_ids=[paragraph.fragment_id, *(f.fragment_id for f in body)],
        footnotes=footnotes,
    )
    chunk.content_hash = hashlib.sha256(chunk.to_embed_text().encode()).hexdigest()
    return chunk


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None, catalog: EsbirkaCatalog | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="Stáhni znění aktu z otevřených dat e-Sbírky a rozděl ho na JSON chunky."
    )
    ap.add_argument("act", help="Akt ve tvaru sbírka/rok/číslo, např. sb/2012/89")
    ap.add_argument("--prefix", required=True, help="Prefix ID chunků, např. oz")
    ap.add_argument(
        "--date",
        type=date.fromisoformat,
        default=date.today(),
        help="Znění účinné k datu (výchozí: dnes)",
    )
    ap.add_argument("--output", "-o", type=Path, default=None)
    args = ap.parse_args(argv)
    catalog = catalog or EsbirkaCatalog(HttpSparqlClient())

    act = args.act.strip("/")
    try:
        citation = catalog.act_citation(act)
        versions = catalog.versions(act)
        version = pick_version(versions, args.date)
    except LookupError as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Akt: {citation} ({len(versions)} znění)")
    print(f"Znění: {version.valid_from} – {version.valid_to or 'bez omezení'}")

    fragments = catalog.fragments(version)
    print(f"Fragmentů: {len(fragments)}")

    chunks = build_chunks(
        fragments,
        version,
        act=act,
        prefix=args.prefix,
        source=f"e-Sbírka {act}/{version.valid_from}",
    )
    print(f"Nalezeno §: {len(chunks)}")

    if chunks:
        chars = [c.char_count for c in chunks]
        print(f"Průměr: {sum(chars) // len(chars)} znaků")
        print(f"Max: {max(chars)} znaků (§ {max(chunks, key=lambda c: c.char_count).number})")
        with_heading = sum(1 for c in chunks if c.heading)
        print(f"S nadpisem: {with_heading} ({with_heading * 100 // len(chunks)} %)")
        with_group = sum(1 for c in chunks if c.group_heading)
        print(f"Se skupinovým nadpisem: {with_group}")

    out = args.output or Path(f"esbirka_{act.replace('/', '_')}_chunks.json")
    data = [asdict(c) | {"embed_text": c.to_embed_text()} for c in chunks]
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Uloženo: {out}")


if __name__ == "__main__":
    main()
