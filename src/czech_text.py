"""Srovnávání českého textu tak, jak ho píše člověk: bez ohledu na velikost písmen a diakritiku."""

from __future__ import annotations

import re
import sys
import unicodedata

_COMBINING_MARK = "Mn"
# Tabulka, která z rozloženého textu odstraní diakritická znaménka; str.translate je
# výrazně rychlejší než procházet znaky, a název se skládá u desítek tisíc aktů katalogu.
_WITHOUT_MARKS = str.maketrans(
    "",
    "",
    "".join(
        chr(code)
        for code in range(sys.maxunicode + 1)
        if unicodedata.category(chr(code)) == _COMBINING_MARK
    ),
)
# Slovo dotazu odpovídá slovu textu, když se shodují až na koncovku: „občanského“
# a „občanský“. Kratší slova („o“, „a“, „č.“) se musí shodovat celá.
_MIN_STEM = 4
_MAX_ENDING = 3
_WORD = re.compile(r"\w+")


def fold(text: str) -> str:
    """'  Občanský   ZÁKONÍK ' → 'obcansky zakonik'."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return " ".join(decomposed.translate(_WITHOUT_MARKS).split())


def contains_words(text: str, query: str) -> bool:
    """Obsahuje text každé slovo dotazu, až na koncovku a bez ohledu na diakritiku?"""
    text_words = _words(text)
    return all(
        any(_same_word(query_word, text_word) for text_word in text_words)
        for query_word in _words(query)
    )


def _words(text: str) -> set[str]:
    return set(_WORD.findall(fold(text)))


def _same_word(query_word: str, text_word: str) -> bool:
    if len(query_word) < _MIN_STEM:
        return query_word == text_word
    stem = query_word[: max(_MIN_STEM, len(query_word) - _MAX_ENDING)]
    return text_word.startswith(stem)
