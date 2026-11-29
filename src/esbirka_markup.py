"""Převod inline značek textů e-Sbírky na čistý text."""

from __future__ import annotations

import html
import re

_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_CELL_RE = re.compile(r"<t[dh]\b.*?</t[dh]>", re.IGNORECASE | re.DOTALL)
_CELL_BOUNDARY_RE = re.compile(r"</t[dh]>\s*(?=<t[dh]\b)", re.IGNORECASE)
_ROW_END_RE = re.compile(r"</tr>", re.IGNORECASE)
_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.IGNORECASE | re.DOTALL)
_DATA_CELL_RE = re.compile(r"<td\b", re.IGNORECASE)
_CELL_SEPARATOR = " | "
_TAG_RE = re.compile(r"<[^>]+>")
_SPACES_RE = re.compile(r"[ \t\xa0]+")


def clean_text(markup: str) -> str:
    """Odstraní inline značky e-Sbírky (<var>, <a>, <sup>) a normalizuje mezery.

    Tabulky (přílohy) se zploští: řádek tabulky na řádek textu, buňky oddělené svislítkem.
    Zalomení uvnitř buňky je mezera, aby řádek tabulky zůstal jedním řádkem textu.
    """
    text = _CELL_RE.sub(_join_cell_lines, markup)
    text = _BR_RE.sub("\n", text)
    text = _CELL_BOUNDARY_RE.sub(_CELL_SEPARATOR, text)
    text = _ROW_END_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    lines = (_SPACES_RE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _join_cell_lines(cell: re.Match[str]) -> str:
    return _BR_RE.sub(" ", cell.group(0))


def header_line_count(markup: str) -> int:
    """Počet úvodních řádků textu, které tvoří záhlaví tabulky (řádky jen s buňkami <th>)."""
    header_end = 0
    for row in _ROW_RE.finditer(markup):
        if _DATA_CELL_RE.search(row.group(0)):
            break
        header_end = row.end()
    return len(clean_text(markup[:header_end]).splitlines())


# Odkaz na poznámku pod čarou je odkaz, jehož obsahem je jen číslo v <sup> se závorkou.
_FOOTNOTE_REFERENCE_RE = re.compile(r"<a\b[^>]*>\s*<sup>\s*([^<\s]+)\s*</sup>\s*\)\s*</a>")


def footnote_references(markup: str) -> tuple[str, ...]:
    """Čísla poznámek pod čarou, na které markup odkazuje, v pořadí výskytu."""
    return tuple(match.group(1) for match in _FOOTNOTE_REFERENCE_RE.finditer(markup))
