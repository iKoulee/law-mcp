"""Společné datové typy chunku: jedna jednotka předpisu s textem a hierarchií.

`Chunk` píše `chunker_html.py`. `UnitChunk` přidává pole, která nezávisí na zdroji
(platnost, označení, části, poznámky pod čarou, otisk), a rozšiřuje ho
`esbirka_model.EsbirkaChunk`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Self

from law_model import Division

FOOTNOTES_HEADING = "Poznámky pod čarou:"
_BREADCRUMB_SEPARATOR = " > "


class DuplicateChunkIdError(ValueError):
    """Dvě jednotky jednoho znění mají stejné ID chunku."""


def breadcrumb(divisions: Iterable[Division]) -> str:
    """Hierarchie nad jednotkou: prvky členění s názvy od nejvyššího („HLAVA II > Koupě“)."""
    return _BREADCRUMB_SEPARATOR.join(division.title for division in divisions)


@dataclass
class Chunk:
    """Jednotka předpisu připravená k embeddingu.

    `heading` je nadpis jednotky („Svépomoc“), `text` její text bez řádku
    s označením („§ 14“) a `breadcrumb` hierarchie nad ní
    („ČÁST ČTVRTÁ > HLAVA II > Koupě“).
    """

    id: str
    number: str
    heading: str
    text: str
    breadcrumb: str
    source: str
    char_count: int = field(init=False)

    def __post_init__(self) -> None:
        self.char_count = len(self.text)

    def unit_label(self) -> str:
        """Označení jednotky v embed textu; zdroj s jiným druhem jednotek ho přepíše."""
        return f"§ {self.number}"

    def to_embed_text(self) -> str:
        """Text pro embedding model — breadcrumb + nadpis + text."""
        parts: list[str] = []
        if self.breadcrumb:
            parts.append(self.breadcrumb)
        label = self.unit_label()
        if self.heading:
            label += f" – {self.heading}"
        parts.append(label)
        parts.append(self.text)
        return "\n".join(parts)


@dataclass
class UnitChunk(Chunk):
    """Chunk jedné jednotky (nebo její části) v konkrétním znění aktu."""

    eli: str = ""  # ELI jednotky v konkrétním znění
    citation: str = ""  # "§ 6"
    group_heading: str = ""  # skupinový nadpis nad jednotkou
    divisions: list[Division] = field(default_factory=list)  # strukturní předci od nejvyššího
    valid_from: str = ""
    valid_to: str | None = None
    content_hash: str = ""  # otisk embed textu — mění se jen při změně obsahu
    footnotes: list[str] = field(default_factory=list)  # texty odkazovaných poznámek pod čarou
    unit: str = ""  # druh jednotky: paragraf, clanek, preambule, priloha
    label: str = ""  # označení jednotky v textu: "§ 6", "Čl. 5", "Příloha č. 2"
    part: int = 1  # pořadí části dlouhé jednotky rozdělené po odstavcích
    part_count: int = 1

    def embed_header(self) -> str:
        """Řádky embed textu před textem jednotky: hierarchie, skupinový nadpis, označení."""
        lines: list[str] = []
        if self.breadcrumb:
            lines.append(self.breadcrumb)
        if self.group_heading:
            lines.append(self.group_heading)
        label = self.label
        if self.heading:
            label += f" – {self.heading}"
        lines.append(label)
        return "\n".join(lines)

    def to_embed_text(self) -> str:
        lines = [self.embed_header(), self.text]
        if self.footnotes:
            lines.append(FOOTNOTES_HEADING)
            lines.extend(self.footnotes)
        return "\n".join(lines)

    def sealed(self) -> Self:
        """Týž chunk s otiskem svého embed textu (`content_hash`)."""
        return replace(self, content_hash=hashlib.sha256(self.to_embed_text().encode()).hexdigest())


def require_unique_ids(chunks: Iterable[Chunk]) -> None:
    """Ověří, že žádné dva chunky znění nemají stejné ID (`DuplicateChunkIdError`)."""
    seen: set[str] = set()
    for chunk in chunks:
        if chunk.id in seen:
            raise DuplicateChunkIdError(f"Dvě jednotky znění mají stejné ID chunku: {chunk.id}")
        seen.add(chunk.id)
