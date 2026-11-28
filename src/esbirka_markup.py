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
