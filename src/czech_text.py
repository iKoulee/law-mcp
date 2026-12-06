"""Srovnávání českého textu tak, jak ho píše člověk: bez ohledu na velikost písmen a diakritiku."""

from __future__ import annotations

import unicodedata

_COMBINING_MARK = "Mn"


def fold(text: str) -> str:
    """'  Občanský   ZÁKONÍK ' → 'obcansky zakonik'."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    bare = "".join(char for char in decomposed if unicodedata.category(char) != _COMBINING_MARK)
    return " ".join(bare.split())
