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
from dataclasses import dataclass
from typing import Protocol, Self

# Limit záhlaví a textu jedné části ve znacích; měřením ve fázi 3 zůstal 8000.
# Co se do kontextu modelu nevejde, model zkrátí.
MAX_CHUNK_CHARS = 8_000
_LINE_SEPARATOR = "\n"
_PART_ID_SEPARATOR = "#"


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


@dataclass(frozen=True)
class PlannedPart[N]:
    """Část jednotky, ze které vzniká jeden chunk.

    `content` dává text části, `members` uzly, jejichž odkazy na poznámky pod čarou
    část nese.
    """

    content: list[N]
    members: list[N]
    number: int
    count: int

    @classmethod
    def whole(cls, content: list[N], members: list[N]) -> PlannedPart[N]:
        """Jednotka jako jediná část."""
        return cls(content, members, number=1, count=1)


class HeadedChunk(Protocol):
    """Chunk, jehož embed text začíná záhlavím (hierarchie, označení, nadpis)."""

    def embed_header(self) -> str: ...


def chunk_parts[N: SplittableNode, C: HeadedChunk](
    whole: PlannedPart[N], max_chars: int, make_chunk: Callable[[PlannedPart[N]], C]
) -> list[C]:
    """Chunky jednotky: jeden, nebo po jednom na část, když by záhlaví a text přesáhly limit.

    Záhlaví je ve všech částech stejné, limit textu se proto počítá ze záhlaví celé jednotky.
    """
    whole_chunk = make_chunk(whole)
    text_limit = max_chars - len(whole_chunk.embed_header()) - len(_LINE_SEPARATOR)
    parts = plan_parts(whole.content, whole.members, text_limit)
    if len(parts) == 1:
        return [whole_chunk]
    return [make_chunk(part) for part in parts]


def plan_parts[N: SplittableNode](
    content: list[N], members: list[N], text_limit: int
) -> list[PlannedPart[N]]:
    """Rozvrhne jednotku na části, jejichž text nepřesáhne `text_limit` znaků.

    Uzly jednotky mimo její text (nadpis, záhlaví) patří k první části.
    """
    pieces = split_into_parts(content, text_limit)
    if len(pieces) == 1:
        return [PlannedPart.whole(content, members)]
    in_content = set(content)
    outside_content = [node for node in members if node not in in_content]
    return [
        PlannedPart(
            content=piece,
            members=[*outside_content, *piece] if number == 1 else piece,
            number=number,
            count=len(pieces),
        )
        for number, piece in enumerate(pieces, start=1)
    ]


def part_id[N](unit_id: str, part: PlannedPart[N]) -> str:
    """ID chunku části: ID jednotky, u rozdělené jednotky s pořadím části (`…#2`)."""
    if part.count == 1:
        return unit_id
    return f"{unit_id}{_PART_ID_SEPARATOR}{part.number}"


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
