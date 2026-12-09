"""
Chunker pro nařízení EU z EUR-Lex ve formátu HTML (česká verze).

Podporuje dva formáty EUR-Lex HTML:
  - Původní ("oj"): NAŘÍZENÍ z Úředního věstníku (např. 910/2014 z roku 2014)
  - Konsolidovaný ("consolidated"): úplné znění se zahrnutými novelami

Strukturální prvky se liší:

  Původní formát (oj):
    <p class="oj-ti-section-1">KAPITOLA I</p>
    <div class="eli-title">...<span class="oj-bold">OBECNÁ USTANOVENÍ</span>
    <span class="oj-italic">ODDÍL 1</span>             (inline v textu)
    <div class="eli-subdivision" id="art_N">
    <p class="oj-sti-art">Předmět</p>                  (nadpis článku)

  Konsolidovaný formát:
    <p class="title-division-1">KAPITOLA I</p>
    <p class="title-division-2">OBECNÁ USTANOVENÍ</p>  (hned za title-division-1)
    <div class="eli-subdivision" id="art_N">
    <div class="eli-title">Předmět</div>               (nadpis článku, stejné jako oj)
    <a>▼B</a> / <a>▼M1</a>                            (markery verzí — ignorovat)
    <div class="grid-container grid-list">              (výčty místo tabulek)

Výstup je holý seznam chunků (JSON), starý formát, který indexer.py odmítá
do zavedení EUR-Lex (fáze 9 v docs/esbirka-integration.md).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from bs4 import BeautifulSoup as BeautifulSoupType
    from bs4 import Tag

from chunk import Chunk


class ArticleChunk(Chunk):
    """Článek nařízení EU; jednotkou není paragraf, ale článek."""

    def unit_label(self) -> str:
        return f"Článek {self.number}"


# ---------------------------------------------------------------------------
# Detekce formátu
# ---------------------------------------------------------------------------


def _detect_format(soup: BeautifulSoupType) -> str:
    """Vrátí 'consolidated' nebo 'oj' podle struktury dokumentu."""
    if soup.find("p", class_="title-division-1"):
        return "consolidated"
    return "oj"


# ---------------------------------------------------------------------------
# Extrakce textu
# ---------------------------------------------------------------------------

_AMENDMENT_MARKER_RE = re.compile(r"^[▼►]\s*[A-Z0-9]+\s*$")


def _strip_amendment_markers(elem: Tag) -> None:
    """Odstraní EUR-Lex markery verzí (▼B, ▼M1...) jako navigační <a> elementy."""
    from bs4 import Tag as BsTag

    for a in list(elem.find_all("a")):
        if isinstance(a, BsTag) and _AMENDMENT_MARKER_RE.match(a.get_text(strip=True)):
            a.decompose()


def _extract_elem_text(elem: Tag) -> str:
    """
    Rekurzivně extrahuje text z HTML elementu.
    Zvládá EUR-Lex tabulky 4%/96% (původní formát)
    i grid-container/grid-list divy (konsolidovaný formát) pro výčty.
    """
    from bs4 import Tag as BsTag

    if not isinstance(elem, BsTag):
        return ""

    if elem.name == "table":
        rows = []
        for row in elem.find_all("tr", recursive=False):
            cells = row.find_all("td", recursive=False)
            if len(cells) == 2:
                left = cells[0].get_text(strip=True)
                right = _extract_elem_text(cells[1])
                if left and right:
                    rows.append(f"{left} {right}")
                elif right:
                    rows.append(right)
            elif cells:
                rows.append(" ".join(c.get_text(strip=True) for c in cells))
        return "\n".join(r for r in rows if r)

    def _clean_text(t: str) -> str:
        t = t.replace("\xa0", " ")
        return re.sub(r"  +", " ", t).strip()

    if elem.name in ("p", "span"):
        return _clean_text(elem.get_text(strip=True))

    # div a ostatní — rekurze přes BsTag children
    child_tags = [c for c in elem.children if isinstance(c, BsTag)]
    if not child_tags:
        # Listový element bez dalších tagů — vrať text přímo
        return _clean_text(elem.get_text(strip=True))

    parts = []
    for child in child_tags:
        t = _extract_elem_text(child)
        if t:
            parts.append(t)
    return "\n".join(parts)


def _extract_article_text(art_div: Tag) -> str:
    """
    Extrahuje text článku, přeskočí navigační/nadpisové elementy.
    Odstraní EUR-Lex markery verzí.
    """
    from bs4 import Tag as BsTag

    # Odstraň markery verzí
    _strip_amendment_markers(art_div)

    lines = []
    SKIP_CLASSES = {"eli-title", "oj-ti-art", "title-article-norm", "stitle-article-norm", "modref"}

    for child in art_div.children:
        if not isinstance(child, BsTag):
            continue
        classes = set(child.get("class") or [])
        if classes & SKIP_CLASSES:
            continue
        t = _extract_elem_text(child)
        if t:
            lines.append(t)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Parser — původní formát (oj)
# ---------------------------------------------------------------------------


def _parse_oj(soup: BeautifulSoupType, path: Path, prefix: str) -> list[Chunk]:
    """Parser pro původní EUR-Lex formát (Úřední věstník)."""
    chunks: list[Chunk] = []

    art_divs = soup.find_all("div", id=re.compile(r"^art_\d+$"))

    def find_prev_section(elem: Tag, starts_with: str) -> Tag | None:
        current = elem
        while True:
            found = current.find_previous("p", class_="oj-ti-section-1")
            if found is None:
                return None
            if found.get_text(strip=True).startswith(starts_with):
                return found
            current = found

    for art_div in art_divs:
        # Atribut id má v EUR-Lex vždy jednu hodnotu, typ z bs4 připouští i seznam.
        art_num = cast(str, art_div.get("id", ""))[4:]

        title_p = art_div.find("p", class_="oj-sti-art")
        heading = title_p.get_text(strip=True) if title_p else ""

        # KAPITOLA
        prev_ch_p = find_prev_section(art_div, "KAPITOLA")
        kapitola = prev_ch_p.get_text(strip=True) if prev_ch_p else ""
        if prev_ch_p:
            ch_title_div = prev_ch_p.find_next("div", class_="eli-title")
            if ch_title_div:
                nearest_sec = ch_title_div.find_previous("p", class_="oj-ti-section-1")
                if nearest_sec == prev_ch_p:
                    ch_title = ch_title_div.get_text(strip=True)
                    if ch_title:
                        kapitola = kapitola + " " + ch_title

        # ODDÍL
        prev_odd_p = find_prev_section(art_div, "ODDÍL")
        oddil = ""
        if prev_odd_p and prev_ch_p:
            odd_prev_cap = find_prev_section(prev_odd_p, "KAPITOLA")
            if odd_prev_cap == prev_ch_p:
                oddil_text = prev_odd_p.get_text(strip=True)
                odd_title_div = prev_odd_p.find_next("div", class_="eli-title")
                if odd_title_div:
                    nearest_sec2 = odd_title_div.find_previous("p", class_="oj-ti-section-1")
                    if nearest_sec2 == prev_odd_p:
                        odd_title = odd_title_div.get_text(strip=True)
                        if odd_title:
                            oddil_text = oddil_text + " " + odd_title
                oddil = oddil_text

        breadcrumb = " > ".join(p for p in [kapitola, oddil] if p)
        text = _extract_article_text(art_div)

        chunks.append(
            ArticleChunk(
                id=f"{prefix}_čl_{art_num}",
                number=art_num,
                heading=heading,
                text=text,
                breadcrumb=breadcrumb,
                source=path.name,
            )
        )

    return chunks


# ---------------------------------------------------------------------------
# Parser — konsolidovaný formát
# ---------------------------------------------------------------------------


def _parse_consolidated(soup: BeautifulSoupType, path: Path, prefix: str) -> list[Chunk]:
    """Parser pro konsolidovaný EUR-Lex formát (úplné znění s novelami)."""
    chunks: list[Chunk] = []

    art_divs = soup.find_all("div", id=re.compile(r"^art_\d+$"))

    def find_prev_division(elem: Tag, starts_with: str) -> Tag | None:
        """Najde nejbližší předcházející p.title-division-1 začínající daným textem."""
        current = elem
        while True:
            found = current.find_previous("p", class_="title-division-1")
            if found is None:
                return None
            txt = found.get_text(strip=True).replace("\xa0", " ")
            if txt.startswith(starts_with):
                return found
            current = found

    for art_div in art_divs:
        # Atribut id má v EUR-Lex vždy jednu hodnotu, typ z bs4 připouští i seznam.
        art_num = cast(str, art_div.get("id", ""))[4:]

        # Nadpis článku — v eli-title uvnitř article divu
        title_div = art_div.find("div", class_="eli-title")
        heading = title_div.get_text(strip=True) if title_div else ""

        # KAPITOLA — nejbližší předcházející title-division-1 začínající "KAPITOLA"
        prev_ch = find_prev_division(art_div, "KAPITOLA")
        kapitola = ""
        if prev_ch:
            ch_text = prev_ch.get_text(strip=True).replace("\xa0", " ")
            # Název kapitoly = hned následující sourozenec p.title-division-2
            ch_title_p = prev_ch.find_next_sibling("p", class_="title-division-2")
            if ch_title_p:
                ch_title = ch_title_p.get_text(strip=True)
                kapitola = ch_text + " " + ch_title
            else:
                kapitola = ch_text

        # ODDÍL — nejbližší předcházející title-division-1 začínající "ODDÍL"
        prev_odd = find_prev_division(art_div, "ODDÍL")
        oddil = ""
        if prev_odd and prev_ch:
            # ODDÍL musí patřit ke stejné KAPITOLE
            odd_prev_cap = find_prev_division(prev_odd, "KAPITOLA")
            if odd_prev_cap == prev_ch:
                odd_text = prev_odd.get_text(strip=True).replace("\xa0", " ")
                odd_title_p = prev_odd.find_next_sibling("p", class_="title-division-2")
                if odd_title_p:
                    oddil = odd_text + " " + odd_title_p.get_text(strip=True)
                else:
                    oddil = odd_text

        breadcrumb = " > ".join(p for p in [kapitola, oddil] if p)
        text = _extract_article_text(art_div)

        chunks.append(
            ArticleChunk(
                id=f"{prefix}_čl_{art_num}",
                number=art_num,
                heading=heading,
                text=text,
                breadcrumb=breadcrumb,
                source=path.name,
            )
        )

    return chunks


# ---------------------------------------------------------------------------
# Veřejné API
# ---------------------------------------------------------------------------


def parse_html(path: Path, prefix: str = "eidas") -> list[Chunk]:
    """
    Parsuje EUR-Lex HTML nařízení na seznam Chunk objektů (po článcích).
    Automaticky detekuje původní vs. konsolidovaný formát.

    Args:
        path:   Cesta k HTML souboru staženému z EUR-Lex.
        prefix: Prefix pro ID chunků (výchozí "eidas").

    Returns:
        Seznam Chunk objektů kompatibilních s indexerem.
    """
    from bs4 import BeautifulSoup

    html = path.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    fmt = _detect_format(soup)
    if fmt == "consolidated":
        return _parse_consolidated(soup, path, prefix)
    else:
        return _parse_oj(soup, path, prefix)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Parsuj nařízení EU z EUR-Lex HTML na JSON chunky.")
    ap.add_argument("input", type=Path, help="HTML soubor z EUR-Lex")
    ap.add_argument("--output", "-o", type=Path, default=None)
    ap.add_argument("--prefix", default="eidas", help="Prefix pro ID chunků (výchozí: eidas)")
    ap.add_argument("--no-embed-text", action="store_true", help="Vynech pole embed_text z výstupu")
    args = ap.parse_args()

    if not args.input.exists():
        print(f"Chyba: {args.input} neexistuje.", file=sys.stderr)
        sys.exit(1)

    out = args.output or args.input.with_name(args.input.stem + "_chunks.json")

    print(f"Parsuju: {args.input}")
    chunks = parse_html(args.input, prefix=args.prefix)
    print(f"Nalezeno článků: {len(chunks)}")

    if chunks:
        chars = [c.char_count for c in chunks]
        print(f"Průměr: {sum(chars) // len(chars)} znaků")
        print(f"Min: {min(chars)} znaků (čl. {min(chunks, key=lambda c: c.char_count).number})")
        print(f"Max: {max(chars)} znaků (čl. {max(chunks, key=lambda c: c.char_count).number})")
        with_heading = sum(1 for c in chunks if c.heading)
        print(f"S nadpisem: {with_heading} ({with_heading * 100 // len(chunks)} %)")

    from dataclasses import asdict

    data = []
    for c in chunks:
        d = asdict(c)
        if not args.no_embed_text:
            d["embed_text"] = c.to_embed_text()
        data.append(d)

    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Uloženo: {out}")

    print("\n--- Ukázka 5 článků ---")
    samples = [0, 1, 5, 15, 30]
    for i in samples:
        if i < len(chunks):
            c = chunks[i]
            print(f"\nČl. {c.number} | heading={c.heading!r}")
            print(f"  breadcrumb: {c.breadcrumb}")
            print(f"  text ({c.char_count} zn): {c.text[:120]!r}")


if __name__ == "__main__":
    main()
