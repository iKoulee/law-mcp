"""
Dělení dlouhých jednotek (paragraf, článek, příloha) na části po odstavcích.

Embedding model má omezený kontext a indexer text nad limit zkracuje, konec
dlouhého paragrafu by se tak do vektoru nedostal. Části se skládají z celých
odstavců; odstavec delší než limit se dělí podle svých písmen a bodů.
Fragment, který je sám delší než limit (typicky tabulka přílohy), se dělí
po řádcích; celý zůstane jen řádek delší než limit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace

from esbirka_model import Fragment

_LINE_SEPARATOR = "\n"

type Part = list[Fragment]


def split_into_parts(content: list[Fragment], limit: int) -> list[Part]:
    """Rozdělí fragmenty v pořadí dokumentu na části, jejichž text nepřesáhne `limit` znaků."""
    if text_length(content) <= limit:
        return [content]

    pieces = (piece for group in _top_level_groups(content) for piece in _pieces(group, limit))
    return _pack(pieces, text_length, limit)


def text_length(fragments: list[Fragment]) -> int:
    """Délka textu, který z fragmentů vznikne (řádek na fragment)."""
    return _joined_length([f.text for f in fragments])


def _pieces(group: Part, limit: int) -> list[Part]:
    """Skupina, která se vejde, zůstane celá; jinak její úvod a části jejích potomků."""
    head, descendants = group[0], group[1:]
    if text_length(group) <= limit:
        return [group]
    if not descendants:
        return _line_pieces(head, limit)
    return [[head], *split_into_parts(descendants, limit)]


def _line_pieces(fragment: Fragment, limit: int) -> list[Part]:
    """Fragment delší než limit (typicky tabulka) rozdělený po řádcích textu.

    Záhlaví tabulky se opakuje v každém kusu, bez něj by řádky s čísly nedávaly smysl.
    Tabulka ze samých řádků záhlaví se dělí jako běžný text.
    """
    lines = fragment.text.split(_LINE_SEPARATOR)
    header_size = fragment.header_lines if fragment.header_lines < len(lines) else 0
    header, rows = lines[:header_size], lines[header_size:]

    def length_with_header(piece: list[str]) -> int:
        return _joined_length(header + piece)

    return [
        [replace(fragment, text=_LINE_SEPARATOR.join(header + piece))]
        for piece in _pack(([row] for row in rows), length_with_header, limit)
    ]


def _pack[T](
    pieces: Iterable[list[T]], measure: Callable[[list[T]], int], limit: int
) -> list[list[T]]:
    """Hladově skládá kusy v pořadí do co největších celků, jejichž `measure` nepřesáhne limit."""
    packed: list[list[T]] = []
    current: list[T] = []
    for piece in pieces:
        if current and measure(current + piece) > limit:
            packed.append(current)
            current = []
        current = current + piece
    if current:
        packed.append(current)
    return packed


def _joined_length(lines: list[str]) -> int:
    return len(_LINE_SEPARATOR.join(lines))


def _top_level_groups(content: list[Fragment]) -> list[Part]:
    """Skupiny „fragment nejvyšší úrovně + jeho potomci“."""
    top_depth = min(f.depth for f in content)
    groups: list[Part] = []
    for fragment in content:
        if fragment.depth <= top_depth or not groups:
            groups.append([fragment])
        else:
            groups[-1].append(fragment)
    return groups
