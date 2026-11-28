"""
Dělení dlouhých jednotek (paragraf, článek, příloha) na části po odstavcích.

Embedding model má omezený kontext a indexer text nad limit zkracuje, konec
dlouhého paragrafu by se tak do vektoru nedostal. Části se skládají z celých
odstavců; odstavec delší než limit se dělí podle svých písmen a bodů.
Fragment, který je sám delší než limit, zůstane celý.
"""

from __future__ import annotations

from esbirka_model import Fragment

_LINE_SEPARATOR = "\n"

type Part = list[Fragment]


def split_into_parts(content: list[Fragment], limit: int) -> list[Part]:
    """Rozdělí fragmenty v pořadí dokumentu na části, jejichž text nepřesáhne `limit` znaků."""
    if text_length(content) <= limit:
        return [content]

    parts: list[Part] = []
    current: Part = []
    for group in _top_level_groups(content):
        for piece in _pieces(group, limit):
            if current and text_length(current + piece) > limit:
                parts.append(current)
                current = []
            current = current + piece
    if current:
        parts.append(current)
    return parts


def text_length(fragments: list[Fragment]) -> int:
    """Délka textu, který z fragmentů vznikne (řádek na fragment)."""
    return len(_LINE_SEPARATOR.join(f.text for f in fragments))


def _pieces(group: Part, limit: int) -> list[Part]:
    """Skupina, která se vejde, zůstane celá; jinak její úvod a části jejích potomků."""
    head, descendants = group[0], group[1:]
    if text_length(group) <= limit or not descendants:
        return [group]
    return [[head], *split_into_parts(descendants, limit)]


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
