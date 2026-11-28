"""Převod inline značek textů e-Sbírky na čistý text."""

from __future__ import annotations

import html
import re

_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACES_RE = re.compile(r"[ \t\xa0]+")


def clean_text(markup: str) -> str:
    """Odstraní inline značky e-Sbírky (<var>, <a>, <sup>) a normalizuje mezery."""
    text = _BR_RE.sub("\n", markup)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    lines = (_SPACES_RE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


# Odkaz na poznámku pod čarou je odkaz, jehož obsahem je jen číslo v <sup> se závorkou.
_FOOTNOTE_REFERENCE_RE = re.compile(r"<a\b[^>]*>\s*<sup>\s*([^<\s]+)\s*</sup>\s*\)\s*</a>")


def footnote_references(markup: str) -> tuple[str, ...]:
    """Čísla poznámek pod čarou, na které markup odkazuje, v pořadí výskytu."""
    return tuple(match.group(1) for match in _FOOTNOTE_REFERENCE_RE.finditer(markup))
