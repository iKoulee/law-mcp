"""
Chunker zákonných textů z docx (formát PSP) — v3, detekce podle obsahu.

Detekce struktury je založená na textu odstavců, nikoli na názvech stylů Word.
Důvod: styly jsou specifické pro každý zákon a nelze je sdílet napříč dokumenty.

Detekční pravidla:
  § marker    = odstavec jehož text je přesně "§ NNN" (případně "§ NNNa")
  Hierarchie  = text začíná klíčovým slovem (ČÁST, HLAVA, Díl, Oddíl, Pododdíl)
  Nadpis §    = krátký řádek hned za § markrem, který není podnadpis/seznam/věta
  Tělo §      = vše ostatní za § markerem
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import docx

# ---------------------------------------------------------------------------
# Konfigurace — detekce podle obsahu (funguje napříč všemi zákony)
# ---------------------------------------------------------------------------

_LEVELS_ORDER = ["cast", "hlava", "dil", "oddil"]

_HIERARCHY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^ČÁST\b"), "cast"),
    (re.compile(r"^HLAVA\b"), "hlava"),
    (re.compile(r"^Díl\s+\d"), "dil"),
    (re.compile(r"^Oddíl\s+\d"), "oddil"),  # Oddíl i Pododdíl sdílejí klíč 'oddil'
    (re.compile(r"^Pododdíl\s+\d"), "oddil"),
]

# § marker: odstavec obsahuje POUZE "§ NNN" — žádný jiný text
# [a-z]* pokrývá i vícepísmenné přípony jako § 7zb (starší zákony)
_PARA_MARKER_RE = re.compile(r"^§\s*(\d+[a-z]*)\s*$")

_HEADING_MAX_LEN = 100

# ---------------------------------------------------------------------------
# Datový typ
# ---------------------------------------------------------------------------


@dataclass
class Chunk:
    id: str
    number: str
    heading: str  # Nadpis paragrafu ("Svépomoc", "Kupní smlouva"...)
    text: str  # Čistý text paragrafu (bez § NNN řádku)
    breadcrumb: str  # Hierarchický kontext ("ČÁST ČTVRTÁ > HLAVA II > Koupě")
    source: str
    char_count: int = field(init=False)

    def __post_init__(self) -> None:
        self.char_count = len(self.text)

    def to_embed_text(self) -> str:
        """Text pro embedding model — breadcrumb + nadpis + text."""
        parts: list[str] = []
        if self.breadcrumb:
            parts.append(self.breadcrumb)
        label = f"§ {self.number}"
        if self.heading:
            label += f" – {self.heading}"
        parts.append(label)
        parts.append(self.text)
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# Pomocné funkce
# ---------------------------------------------------------------------------

_NBSP = "\xa0"


def _clean(text: str) -> str:
    """Normalizuj non-breaking spaces a vícenásobné mezery."""
    text = text.replace(_NBSP, " ")
    text = re.sub(r"  +", " ", text)
    return text.strip()


def _detect_hierarchy(text: str) -> str | None:
    """Vrátí úroveň hierarchie pokud text je nadpis sekce, jinak None."""
    for pattern, level in _HIERARCHY_PATTERNS:
        if pattern.match(text):
            return level
    return None


def _is_heading(text: str, next_text: str) -> bool:
    """
    Vrátí True pokud text vypadá jako nadpis § (substantivní fráze),
    nikoli jako tělo textu (věta, odrážka, podnadpis).
    """
    if not text or len(text) > _HEADING_MAX_LEN:
        return False
    # Podnadpis odstavce: (1), (2), ...
    if re.match(r"^\(\d+\)", text):
        return False
    # Odrážka výčtu — české zákony používají výhradně malá písmena: a), b), ...
    if re.match(r"^[a-záčďéěíňóřšťúůýž]\)", text):
        return False
    # Hierarchický nadpis (ČÁST, HLAVA, ...)
    if _detect_hierarchy(text) is not None:
        return False
    # Věty končí interpunkcí; nadpisy (substantivní fráze) ne
    if text[-1] in ".,:;!?":
        return False
    # Úvodní věta před výčtem a)/b)/c) — nemá koncovou interpunkci,
    # ale následující řádek je odrážka
    if next_text and re.match(r"^[a-záčďéěíňóřšťúůýž]\)", next_text):
        return False
    return True


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def parse_docx(path: Path, prefix: str = "oz") -> list[Chunk]:
    doc = docx.Document(str(path))
    chunks: list[Chunk] = []

    hier: dict[str, str] = {}
    cur_num: str | None = None
    cur_heading: str = ""
    cur_lines: list[str] = []

    # Pre-collect all paragraphs (cleaned text) to allow look-ahead
    all_paras = [_clean(p.text) for p in doc.paragraphs]

    def breadcrumb() -> str:
        parts = []
        for level in _LEVELS_ORDER:
            if level in hier:
                parts.append(hier[level])
        return " > ".join(parts)

    def flush() -> None:
        nonlocal cur_num, cur_heading, cur_lines
        if cur_num is None:
            return
        text = "\n".join(cur_lines).strip()
        chunks.append(
            Chunk(
                id=f"{prefix}_§_{cur_num}",
                number=cur_num,
                heading=cur_heading,
                text=text,
                breadcrumb=breadcrumb(),
                source=path.name,
            )
        )
        cur_num = None
        cur_heading = ""
        cur_lines = []

    idx = 0
    while idx < len(all_paras):
        text = all_paras[idx]
        idx += 1

        # Prázdný odstavec — oddělovač uvnitř paragrafu
        if not text:
            if cur_num is not None and cur_lines:
                cur_lines.append("")
            continue

        # 1) Hierarchický nadpis sekce (ČÁST, HLAVA, Díl, Oddíl, Pododdíl)
        level = _detect_hierarchy(text)
        if level is not None:
            flush()
            start = _LEVELS_ORDER.index(level) if level in _LEVELS_ORDER else len(_LEVELS_ORDER)
            for lvl in _LEVELS_ORDER[start:]:
                hier.pop(lvl, None)

            # Pohled dopředu: absorb nazev (název sekce na následujícím řádku)
            nazev_idx = next((j for j in range(idx, len(all_paras)) if all_paras[j]), None)
            nxt = all_paras[nazev_idx] if nazev_idx is not None else ""
            # Absorbuj pouze pokud nxt vypadá jako nadpis (ne tělo textu ani § marker)
            if (
                nxt
                and _detect_hierarchy(nxt) is None
                and not _PARA_MARKER_RE.match(nxt)
                and _is_heading(nxt, "")
            ):
                hier[level] = text + " " + nxt
                # nxt je neprázdné jen tehdy, když se nazev_idx našel
                idx = nazev_idx + 1  # type: ignore[operator]
            else:
                hier[level] = text
            continue

        # 2) Marker nového paragrafu: "§ NNN"
        m = _PARA_MARKER_RE.match(text)
        if m:
            flush()
            cur_num = m.group(1)
            # Pohled dopředu: hledej nadpis § (první neprázdný řádek)
            candidates = [
                all_paras[j] for j in range(idx, min(idx + 5, len(all_paras))) if all_paras[j]
            ]
            cand = candidates[0] if candidates else ""
            after = candidates[1] if len(candidates) > 1 else ""
            if _is_heading(cand, after):
                cur_heading = cand
                nxt_idx = next((j for j in range(idx, len(all_paras)) if all_paras[j]), None)
                idx = (nxt_idx + 1) if nxt_idx is not None else len(all_paras)
            continue

        # 3) Tělo paragrafu
        if cur_num is not None:
            cur_lines.append(text)

    flush()
    return chunks


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Parsuj zákon z docx (PSP) na JSON chunky.")
    ap.add_argument("input", type=Path)
    ap.add_argument("--output", "-o", type=Path, default=None)
    ap.add_argument("--prefix", default="oz")
    ap.add_argument("--no-embed-text", action="store_true", help="Vynech pole embed_text z výstupu")
    args = ap.parse_args()

    if not args.input.exists():
        print(f"Chyba: {args.input} neexistuje.", file=sys.stderr)
        sys.exit(1)

    out = args.output or args.input.with_name(args.input.stem + "_chunks.json")

    print(f"Parsuju: {args.input}")
    chunks = parse_docx(args.input, prefix=args.prefix)
    print(f"Nalezeno §: {len(chunks)}")

    if chunks:
        chars = [c.char_count for c in chunks]
        print(f"Průměr: {sum(chars) // len(chars)} znaků")
        print(f"Min: {min(chars)} znaků (§ {min(chunks, key=lambda c: c.char_count).number})")
        print(f"Max: {max(chars)} znaků (§ {max(chunks, key=lambda c: c.char_count).number})")
        with_heading = sum(1 for c in chunks if c.heading)
        print(f"S nadpisem: {with_heading} ({with_heading * 100 // len(chunks)} %)")

    data = []
    for c in chunks:
        d = asdict(c)
        if not args.no_embed_text:
            d["embed_text"] = c.to_embed_text()
        data.append(d)

    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Uloženo: {out}")

    # Ukázka
    print("\n--- Ukázka 5 chunků ---")
    samples = [0, 1, 13, 100, 1199]
    for i in samples:
        if i < len(chunks):
            c = chunks[i]
            print(f"\n§ {c.number} | heading={c.heading!r}")
            print(f"  breadcrumb: {c.breadcrumb}")
            print(f"  text ({c.char_count} zn): {c.text[:120]!r}")


if __name__ == "__main__":
    main()
