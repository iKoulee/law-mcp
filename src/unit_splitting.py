"""
Dělení dlouhých jednotek (paragraf, článek, příloha) na části po odstavcích.

Embedding model má omezený kontext a indexer text nad limit zkracuje, konec
dlouhého paragrafu by se tak do vektoru nedostal. Části se skládají z celých
odstavců; odstavec delší než limit se dělí podle svých písmen a bodů.
Uzel, který je sám delší než limit (typicky tabulka přílohy), se dělí
po řádcích; celý zůstane jen řádek delší než limit.

Modul nezná žádný zdroj: dělí cokoli, co splňuje `SplittableNode`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Protocol, Self

_LINE_SEPARATOR = "\n"


class SplittableNode(Protocol):
    """Uzel jednotky v pořadí dokumentu: jeho text je jeden řádek textu jednotky."""

    @property
    def depth(self) -> int:
        """Hloubka ve stromu; potomci uzlu jsou za ním a hlubší."""
        ...

    @property
    def text(self) -> str: ...

    @property
    def header_lines(self) -> int:
        """Úvodní řádky textu, které tvoří záhlaví tabulky."""
        ...

    def with_text(self, text: str) -> Self:
        """Týž uzel s jiným textem (kus tabulky rozdělené po řádcích)."""
        ...


def split_into_parts[N: SplittableNode](content: list[N], limit: int) -> list[list[N]]:
    """Rozdělí uzly v pořadí dokumentu na části, jejichž text nepřesáhne `limit` znaků."""
    if text_length(content) <= limit:
        return [content]

    pieces = (piece for group in _top_level_groups(content) for piece in _pieces(group, limit))
    return _pack(pieces, text_length, limit)


def text_length(nodes: Sequence[SplittableNode]) -> int:
    """Délka textu, který z uzlů vznikne (řádek na uzel)."""
    return _joined_length([node.text for node in nodes])


def _pieces[N: SplittableNode](group: list[N], limit: int) -> list[list[N]]:
    """Skupina, která se vejde, zůstane celá; jinak její úvod a části jejích potomků."""
    head, descendants = group[0], group[1:]
    if text_length(group) <= limit:
        return [group]
    if not descendants:
        return _line_pieces(head, limit)
    return [[head], *split_into_parts(descendants, limit)]


def _line_pieces[N: SplittableNode](node: N, limit: int) -> list[list[N]]:
    """Uzel delší než limit (typicky tabulka) rozdělený po řádcích textu.

    Záhlaví tabulky se opakuje v každém kusu, bez něj by řádky s čísly nedávaly smysl.
    Tabulka ze samých řádků záhlaví se dělí jako běžný text.
    """
    lines = node.text.split(_LINE_SEPARATOR)
    header_size = node.header_lines if node.header_lines < len(lines) else 0
    header, rows = lines[:header_size], lines[header_size:]

    def length_with_header(piece: list[str]) -> int:
        return _joined_length(header + piece)

    return [
        [node.with_text(_LINE_SEPARATOR.join(header + piece))]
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


def _top_level_groups[N: SplittableNode](content: list[N]) -> list[list[N]]:
    """Skupiny „uzel nejvyšší úrovně + jeho potomci“."""
    top_depth = min(node.depth for node in content)
    groups: list[list[N]] = []
    for node in content:
        if node.depth <= top_depth or not groups:
            groups.append([node])
        else:
            groups[-1].append(node)
    return groups
