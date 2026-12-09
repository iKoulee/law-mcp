"""Společný datový typ chunku: jedna jednotka předpisu s textem a hierarchií.

Píše ho `chunker_html.py` a rozšiřuje `esbirka_model.EsbirkaChunk`.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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
