"""
Porovná dva JSON soubory s chunky téhož předpisu (např. dvě znění nebo výstupy
chunkeru s jiným nastavením).

Čte holý seznam chunků (výstup dřívějších chunkerů z docx a HTML) i soubor
chunků s popisem aktu a znění (chunker_esbirka.py, esbirka_load.py,
eurlex_load.py).

Páruje chunky podle čísla paragrafu a hlásí rozdíly v sadě paragrafů,
v textech a v nadpisech. Texty se před porovnáním normalizují (mezery,
zalomení řádků), aby se hlásily jen obsahové rozdíly.

Použití:
  uv run python tools/compare_chunks.py stare.json nove.json --examples 5
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
from pathlib import Path
from typing import Any

type ChunkDict = dict[str, Any]

_WHITESPACE_RE = re.compile(r"\s+")


def load(path: Path) -> dict[str, ChunkDict]:
    """Chunky podle čísla paragrafu; části rozděleného paragrafu se spojí do jednoho."""
    by_number: dict[str, ChunkDict] = {}
    for chunk in _chunks(json.loads(path.read_text(encoding="utf-8"))):
        number = chunk["number"]
        if _is_continuation(chunk) and number in by_number:
            joined = by_number[number]
            by_number[number] = joined | {"text": f"{joined['text']}\n{chunk['text']}"}
            continue
        if number in by_number:
            print(f"  ! {path.name}: duplicitní § {number}")
        by_number[number] = chunk
    return by_number


def _chunks(document: Any) -> list[ChunkDict]:
    """Chunky ze souboru s popisem aktu a znění i ze staršího holého seznamu."""
    chunks: list[ChunkDict] = document["chunks"] if isinstance(document, dict) else document
    return chunks


def _is_continuation(chunk: ChunkDict) -> bool:
    """Další než první část paragrafu rozděleného chunkerem e-Sbírky."""
    return int(chunk.get("part", 1)) > 1


def normalize(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text.replace("\xa0", " ")).strip()


def first_difference(old: str, new: str, context: int = 60) -> str:
    """Vrátí okolí prvního místa, kde se texty liší."""
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        limit = 4 * context
        return (
            f"      staré: …{old[max(0, i1 - context) : i2 + context][:limit]}…\n"
            f"      nové:  …{new[max(0, j1 - context) : j2 + context][:limit]}…"
        )
    return ""


def main() -> None:
    ap = argparse.ArgumentParser(description="Porovnej dva soubory s chunky téhož předpisu.")
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--examples", type=int, default=5, help="Počet ukázek u každého typu rozdílu")
    args = ap.parse_args()

    old, new = load(args.old), load(args.new)
    common = [n for n in old if n in new]

    print(f"Staré: {len(old)} §   Nové: {len(new)} §   Společné: {len(common)}")
    for label, numbers in (
        ("Jen ve starém", [n for n in old if n not in new]),
        ("Jen v novém", [n for n in new if n not in old]),
    ):
        if numbers:
            print(f"{label} ({len(numbers)}): {', '.join(numbers[:30])}")

    text_diffs = [n for n in common if normalize(old[n]["text"]) != normalize(new[n]["text"])]
    heading_diffs = [
        n for n in common if normalize(old[n]["heading"]) != normalize(new[n]["heading"])
    ]
    breadcrumb_diffs = [
        n for n in common if normalize(old[n]["breadcrumb"]) != normalize(new[n]["breadcrumb"])
    ]

    print(f"\nText shodný:       {len(common) - len(text_diffs)} / {len(common)}")
    print(f"Nadpis shodný:     {len(common) - len(heading_diffs)} / {len(common)}")
    print(f"Breadcrumb shodný: {len(common) - len(breadcrumb_diffs)} / {len(common)}")

    if text_diffs:
        print(f"\n--- Rozdíly v textu ({len(text_diffs)}) ---")
        for n in text_diffs[: args.examples]:
            a, b = normalize(old[n]["text"]), normalize(new[n]["text"])
            ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
            print(f"  § {n}  (shoda {ratio:.1%}, {len(a)} → {len(b)} znaků)")
            print(first_difference(a, b))

    for title, numbers, key in (
        ("Rozdíly v nadpisu", heading_diffs, "heading"),
        ("Rozdíly v breadcrumbu", breadcrumb_diffs, "breadcrumb"),
    ):
        if numbers:
            print(f"\n--- {title} ({len(numbers)}) ---")
            for n in numbers[: args.examples]:
                print(f"  § {n}\n      staré: {old[n][key]!r}\n      nové:  {new[n][key]!r}")


if __name__ == "__main__":
    main()
