"""
Chunker právních aktů z otevřených dat e-Sbírky (SPARQL endpoint) — prototyp.

Zdroj: https://opendata.eselpoint.gov.cz/sparql (bez registrace).

e-Sbírka ukládá každé znění aktu jako strom fragmentů (část, hlava, díl,
paragraf, odstavec, písmeno, bod…). Chunker stáhne celý strom jednoho znění
jedním dotazem a složí z něj jeden chunk na paragraf — stejný formát jako
chunker.py a chunker_html.py, rozšířený o identifikaci v e-Sbírce.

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

import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from chunker import Chunk  # sdílený datový typ

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------

SPARQL_ENDPOINT = "https://opendata.eselpoint.gov.cz/sparql"
IRI_BASE = "https://opendata.eselpoint.gov.cz/esel-esb/"
VOCAB = "https://slovník.gov.cz/datový/sbírka/pojem/"
USER_AGENT = "legal-mcp/0.1"
TIMEOUT_S = 180

_STRUCTURAL_TYPES = frozenset({"Cast", "Hlava", "Dil", "Oddil", "Pododdil"})
_HEADING_BELOW = "Nadpis_pod"
_HEADING_ABOVE = "Nadpis_nad"
_PARAGRAPH = "Paragraf"

_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACES_RE = re.compile(r"[ \t\xa0]+")
_PARA_NUMBER_RE = re.compile(r"§\s*(\d+[a-z]*)")

type HierKey = tuple[tuple[int, ...], ...]

# ---------------------------------------------------------------------------
# Datové typy
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Version:
    """Jedno znění právního aktu."""

    iri: str
    valid_from: str          # ISO datum; vyhlášené znění má "0000-00-00"
    valid_to: str | None     # None = bez omezení

    def is_effective_on(self, day: date) -> bool:
        iso = day.isoformat()
        return self.valid_from <= iso and (self.valid_to is None or iso <= self.valid_to)


@dataclass(frozen=True)
class Fragment:
    """Uzel stromu fragmentů jednoho znění."""

    path: str                # část IRI za zněním, např. "/dokument/norma/cast_1/par_6"
    key: HierKey             # pozice ve stromu, řadí se podle ní
    kind: str                # typ fragmentu z číselníku (Paragraf, Odstavec_Dc…)
    fragment_id: int         # ID textu; nezměněný text má stejné ID napříč zněními
    citation: str            # "§ 6 odst. 1", prázdné u nadpisů a virtuálních uzlů
    text: str                # očištěný text

    @property
    def depth(self) -> int:
        return len(self.key)

    def is_descendant_of(self, other: Fragment) -> bool:
        return self.depth > other.depth and self.key[: other.depth] == other.key


@dataclass
class EsbirkaChunk(Chunk):
    """Chunk rozšířený o identifikaci v e-Sbírce."""

    eli: str = ""                    # ELI paragrafu v konkrétním znění
    act: str = ""                    # "sb/2012/89"
    citation: str = ""               # "§ 6"
    group_heading: str = ""          # skupinový nadpis nad paragrafem
    valid_from: str = ""
    valid_to: str | None = None
    fragment_ids: list[int] = field(default_factory=list)
    content_hash: str = ""           # otisk embed textu — mění se jen při změně obsahu

    def to_embed_text(self) -> str:
        parts: list[str] = []
        if self.breadcrumb:
            parts.append(self.breadcrumb)
        if self.group_heading:
            parts.append(self.group_heading)
        label = f"§ {self.number}"
        if self.heading:
            label += f" – {self.heading}"
        parts.append(label)
        parts.append(self.text)
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------


def sparql(query: str) -> list[dict[str, str]]:
    """Spustí SELECT dotaz a vrátí řádky jako slovníky proměnná → hodnota."""
    body = urllib.parse.urlencode({"query": query}).encode()
    request = urllib.request.Request(
        SPARQL_ENDPOINT,
        data=body,
        headers={
            "Accept": "application/sparql-results+json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        payload = json.load(response)
    return [
        {name: cell["value"] for name, cell in row.items()}
        for row in payload["results"]["bindings"]
    ]


def fetch_act_citation(act: str) -> str:
    rows = sparql(f"""
        PREFIX s: <{VOCAB}>
        SELECT ?citation WHERE {{ <{IRI_BASE}eli/cz/{act}> s:citace-právního-aktu ?citation }}
    """)
    if not rows:
        raise LookupError(f"Akt {act!r} v e-Sbírce nenalezen.")
    return rows[0]["citation"]


def fetch_versions(act: str) -> list[Version]:
    rows = sparql(f"""
        PREFIX s: <{VOCAB}>
        SELECT ?version ?valid_from ?valid_to WHERE {{
          <{IRI_BASE}eli/cz/{act}> s:má-znění ?version .
          OPTIONAL {{ ?version s:účinnost-znění-od ?valid_from }}
          OPTIONAL {{ ?version s:účinnost-znění-do ?valid_to }}
        }}
    """)
    versions = [
        Version(
            iri=row["version"],
            valid_from=row.get("valid_from") or row["version"].rsplit("/", 1)[-1],
            valid_to=row.get("valid_to"),
        )
        for row in rows
    ]
    return sorted(versions, key=lambda v: v.valid_from)


def pick_version(versions: list[Version], day: date) -> Version:
    """Vybere znění účinné k danému dni."""
    effective = [v for v in versions if v.is_effective_on(day)]
    if not effective:
        raise LookupError(f"K datu {day.isoformat()} není účinné žádné znění.")
    return effective[-1]


def fetch_fragments(version: Version) -> list[Fragment]:
    """Stáhne celý strom fragmentů znění, seřazený v pořadí dokumentu."""
    rows = sparql(f"""
        PREFIX s: <{VOCAB}>
        SELECT ?node ?citation ?hierarchy ?fragment ?kind ?text WHERE {{
          <{version.iri}> s:má-fragment-znění ?node .
          ?node s:hierarchie-fragmentu-znění-právního-aktu ?hierarchy ;
                s:obsahuje-fragment ?fragment .
          ?fragment s:má-typ-fragmentu ?kind .
          OPTIONAL {{ ?node s:citace-označení-fragmentu-znění-právního-aktu ?citation }}
          OPTIONAL {{ ?fragment s:text-fragmentu ?text }}
        }}
    """)
    fragments = [
        Fragment(
            path=row["node"].removeprefix(version.iri),
            key=_parse_hierarchy(row["hierarchy"]),
            kind=row["kind"].rsplit("/", 1)[-1],
            fragment_id=int(row["fragment"].rsplit("/", 1)[-1]),
            citation=row.get("citation", ""),
            text=clean_text(row.get("text", "")),
        )
        for row in rows
    ]
    return sorted(fragments, key=lambda f: f.key)


def _parse_hierarchy(value: str) -> HierKey:
    """'/2/1/3/' → ((2,), (1,), (3,)). Podporuje i tečkované úrovně ('1.5')."""
    return tuple(
        tuple(int(part) for part in level.split("."))
        for level in value.strip("/").split("/")
        if level
    )


# ---------------------------------------------------------------------------
# Skládání chunků
# ---------------------------------------------------------------------------


def clean_text(markup: str) -> str:
    """Odstraní inline značky e-Sbírky (<var>, <a>, <sup>) a normalizuje mezery."""
    text = _BR_RE.sub("\n", markup)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    lines = (_SPACES_RE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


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

        chunks.append(_make_chunk(
            paragraph=frag,
            body=[f for f in body if f.kind != _HEADING_BELOW and f.text],
            heading=own_heading,
            group_heading=group_heading,
            breadcrumb=_breadcrumb(frag, by_key, names),
            version=version,
            act=act,
            prefix=prefix,
            source=source,
        ))
    return chunks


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
    )
    chunk.content_hash = hashlib.sha256(chunk.to_embed_text().encode()).hexdigest()
    return chunk


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(
        description="Stáhni znění aktu z otevřených dat e-Sbírky a rozděl ho na JSON chunky."
    )
    ap.add_argument("act", help="Akt ve tvaru sbírka/rok/číslo, např. sb/2012/89")
    ap.add_argument("--prefix", required=True, help="Prefix ID chunků, např. oz")
    ap.add_argument("--date", type=date.fromisoformat, default=date.today(),
                    help="Znění účinné k datu (výchozí: dnes)")
    ap.add_argument("--output", "-o", type=Path, default=None)
    args = ap.parse_args()

    act = args.act.strip("/")
    try:
        citation = fetch_act_citation(act)
        versions = fetch_versions(act)
        version = pick_version(versions, args.date)
    except LookupError as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Akt: {citation} ({len(versions)} znění)")
    print(f"Znění: {version.valid_from} – {version.valid_to or 'bez omezení'}")

    fragments = fetch_fragments(version)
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
