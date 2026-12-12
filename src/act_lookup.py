"""Dohledání aktu tak, jak ho jmenuje člověk: citací, identifikátorem, aliasem nebo názvem."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from czech_text import contains_words, fold
from law_model import Act

# Citace bez diakritiky a malými písmeny: úvodní slova („zakon c.“, „narizeni“),
# označení v závorce („(eu)“), dvě čísla v pořadí, jak je zdroj píše („89/2012“,
# „2024/1183“, „n1/1945“), označení za lomítkem („/es“) a označení sbírky („sb. m. s.“).
_CITATION = re.compile(
    r"[a-z\s.,]*?"
    r"(?:\((?P<parenthesized>[a-z\s,]+)\)\s*)?"
    r"(?:c\.\s*)?"
    r"(?P<first>[a-z]?\d+[a-z]?)\s*/\s*(?P<second>\d+)"
    r"(?:\s*/\s*(?P<slashed>[a-z]+))?"
    r"(?P<trailing>[a-z\s.]*)"
)
_MARK_FILLER = re.compile(r"[\s.,]")
# Pamatované citace: celý katalog aktů (46 134 aktů e-Sbírky v prosinci 2026) s rezervou;
# dotazy serveru ho tedy nezvětšují bez omezení.
_CITATION_CACHE_SIZE = 2**17


@dataclass(frozen=True)
class Citation:
    """Citace aktu: dvě čísla v pořadí, jak je zdroj píše, a označení sbírky nebo řady.

    Označení je bez mezer a teček: „sb“, „sbms“ (Sb. m. s.), „uli“ (Ú. l. I), „eu“, „es“.
    """

    numbers: tuple[str, str]
    mark: str | None

    def names(self, other: Citation) -> bool:
        """Jmenuje citace (dotaz) akt s citací `other`? Bez označení jmenuje akt každé sbírky."""
        return self.numbers == other.numbers and self.mark in (None, other.mark)


@lru_cache(maxsize=_CITATION_CACHE_SIZE)
def parse_citation(text: str) -> Citation | None:
    """Citace z textu dotazu i z citace uložené u aktu; None, když text citací není.

    Výsledek se pamatuje, protože se rozebírají citace celého katalogu aktů.
    """
    match = _CITATION.fullmatch(fold(text).strip())
    if match is None:
        return None
    marks = {
        _MARK_FILLER.sub("", match[group] or "")
        for group in ("parenthesized", "slashed", "trailing")
    } - {""}
    if len(marks) > 1:
        return None
    return Citation((match["first"], match["second"]), next(iter(marks), None))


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
        exact = self.named(reference)
        if not exact:
            raise UnknownActError(reference, suggestions=self._by_words(reference))
        if len(exact) > 1:
            raise AmbiguousActError(reference, exact)
        return exact[0]

    def named(self, reference: str) -> list[Act]:
        """Akty, které odkaz jmenuje přesně: citací, identifikátorem nebo aliasem."""
        return _unique(self._exact(reference))

    def _exact(self, query: str) -> list[Act]:
        return [*self._by_citation(query), *self._by_identifier(query), *self._by_alias(query)]

    def _by_words(self, query: str) -> list[Act]:
        """Akty, jejichž název nebo alias obsahuje každé slovo dotazu; kratší názvy první."""
        if not query.strip():
            return []
        matching = [act for act in self._acts if contains_words(self._names_of(act), query)]
        return sorted(matching, key=lambda act: len(act.title))

    def _names_of(self, act: Act) -> str:
        return " ".join([act.title, *self._aliases.get(act.act_id, ())])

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
        citation = parse_citation(query)
        if citation is None:
            return []
        return [act for act in self._acts if _is_named_by(citation, act)]


def _is_named_by(citation: Citation, act: Act) -> bool:
    stored = parse_citation(act.citation)
    return stored is not None and citation.names(stored)


def _unique(acts: list[Act]) -> list[Act]:
    return list(dict.fromkeys(acts))
