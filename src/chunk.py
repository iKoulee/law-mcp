"""Společný datový typ chunku: jedna jednotka předpisu s textem a hierarchií.

Píše ho `chunker_html.py` a rozšiřuje `esbirka_model.EsbirkaChunk`.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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
