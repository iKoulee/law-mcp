"""Dohledání aktu tak, jak ho jmenuje člověk: citací, identifikátorem, aliasem nebo názvem."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from czech_text import fold
from law_model import Act

# „89/2012 Sb.“, „89/2012“, „1/2000 Sb. m. s.“; za rokem smí být jen označení sbírky.
_CITATION = re.compile(r"(?P<number>\d+[a-z]?)\s*/\s*(?P<year>\d{4})(?P<collection>.*)")
# Označení sbírky v citaci bez mezer a teček → kód sbírky
_COLLECTIONS = {"sb": "sb", "sbms": "sm"}
# Slovo dotazu odpovídá slovu názvu, když se shodují až na koncovku: „občanského“
# a „občanský“. Kratší slova („o“, „a“, „č.“) se musí shodovat celá.
_MIN_STEM = 4
_MAX_ENDING = 3
_WORD = re.compile(r"\w+")


class UnknownActError(LookupError):
    """Žádný akt v databázi neodpovídá přesně tomu, jak ho dotaz jmenuje."""

    def __init__(self, reference: str, suggestions: list[Act]) -> None:
        super().__init__(f"Akt „{reference}“ v databázi není.")
        self.suggestions = suggestions  # akty, jejichž název slova dotazu obsahuje


class AmbiguousActError(LookupError):
    """Dotaz jmenuje víc aktů a nejde poznat, který z nich."""

    def __init__(self, reference: str, candidates: list[Act]) -> None:
        super().__init__(f"„{reference}“ odpovídá víc aktům.")
        self.candidates = candidates


class ActFinder:
    """Akty databáze s jejich aliasy a pravidla, podle kterých se v nich hledá."""

    def __init__(self, acts: Sequence[Act], aliases: Mapping[str, Sequence[str]]) -> None:
        self._acts = acts
        self._aliases = aliases

    def find(self, query: str) -> list[Act]:
        """Akty, které dotaz jmenuje, od nejpřesnější shody."""
        return _unique([*self._exact(query), *self._by_words(query)])

    def resolve(self, reference: str) -> Act:
        """Jediný akt, který odkaz jmenuje citací, identifikátorem nebo aliasem.

        Podle slov z názvu akt nevybírá, protože se slova shodují jen přibližně;
        akty, které by se jimi našly, nabídne ve výjimce.
        """
        exact = _unique(self._exact(reference))
        if not exact:
            raise UnknownActError(reference, suggestions=self._by_words(reference))
        if len(exact) > 1:
            raise AmbiguousActError(reference, exact)
        return exact[0]

    def _exact(self, query: str) -> list[Act]:
        return [*self._by_citation(query), *self._by_identifier(query), *self._by_alias(query)]

    def _by_words(self, query: str) -> list[Act]:
        """Akty, jejichž název nebo alias obsahuje každé slovo dotazu; kratší názvy první."""
        query_words = _words(query)
        if not query_words:
            return []
        matching = [act for act in self._acts if _contains_all(self._words_of(act), query_words)]
        return sorted(matching, key=lambda act: len(act.title))

    def _words_of(self, act: Act) -> set[str]:
        return _words(" ".join([act.title, *self._aliases.get(act.act_id, ())]))

    def _by_identifier(self, query: str) -> list[Act]:
        reference = query.strip()
        return [act for act in self._acts if reference in (act.act_id, act.source_key)]

    def _by_alias(self, query: str) -> list[Act]:
        folded = fold(query)
        return [
            act
            for act in self._acts
            if any(fold(alias) == folded for alias in self._aliases.get(act.act_id, ()))
        ]

    def _by_citation(self, query: str) -> list[Act]:
        match = _CITATION.fullmatch(fold(query))
        if match is None:
            return []
        collection_mark = re.sub(r"[\s.]", "", match["collection"])
        if collection_mark and collection_mark not in _COLLECTIONS:
            return []
        collection = _COLLECTIONS.get(collection_mark)
        return [
            act
            for act in self._acts
            if act.number == match["number"]
            and act.year == int(match["year"])
            and collection in (None, act.collection)
        ]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(fold(text)))


def _contains_all(title_words: set[str], query_words: set[str]) -> bool:
    return all(
        any(_same_word(query_word, title_word) for title_word in title_words)
        for query_word in query_words
    )


def _same_word(query_word: str, title_word: str) -> bool:
    if len(query_word) < _MIN_STEM:
        return query_word == title_word
    stem = query_word[: max(_MIN_STEM, len(query_word) - _MAX_ENDING)]
    return title_word.startswith(stem)


def _unique(acts: list[Act]) -> list[Act]:
    return list(dict.fromkeys(acts))
