"""Lehký český stemmer: odřízne pádovou a přivlastňovací koncovku.

Jde o „light stemmer“ L. Dolamic a J. Savoye (Indexing and stemming approaches
for the Czech language, 2009), který v hledání v češtině obstál stejně dobře
jako agresivnější stemmery a nemýlí se tolik. Stemmer dostává slovo malými
písmeny, s diakritikou nebo bez ní: pádové koncovky zná v obou podobách, takže
dotaz psaný bez háčků a čárek („vlastnickeho“) dostane po odstranění diakritiky
stejný kmen jako text zákona („vlastnického“).
"""

from __future__ import annotations

from czech_text import fold


def _with_folded(endings: tuple[str, ...]) -> tuple[str, ...]:
    """Koncovky i v podobě bez diakritiky; každá jen jednou."""
    return tuple(dict.fromkeys([*endings, *(fold(ending) for ending in endings)]))


# Pádové koncovky podle délky, od nejdelší. Číslo je nejmenší délka slova, od které
# se koncovka odřízne, aby z krátkých slov nezůstal jen zlomek.
_CASE_ENDINGS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (8, _with_folded(("atech",))),
    (7, _with_folded(("ětem", "etem", "atům"))),
    (
        6,
        _with_folded((
            "ech", "ich", "ích", "ého", "ěmi", "emi", "ému", "ěte", "ete", "ěti", "eti",
            "ího", "iho", "ími", "ímu", "imu", "ách", "ata", "aty", "ých", "ama", "ami",
            "ové", "ovi", "ými",
        )),
    ),
    (
        5,
        _with_folded(("em", "es", "ém", "ím", "ům", "at", "ám", "os", "us", "ým", "mi", "ou")),
    ),
)  # fmt: skip
_VOWEL_ENDING_MIN_LENGTH = 4
_VOWEL_ENDINGS = frozenset("aeiouůyáéíýě")
_POSSESSIVE_MIN_LENGTH = 6
# Bez diakritiky jen tam, kde nic nerozbije: „ův“ bez čárky je „uv“, a to by
# ze „smlouv“ udělalo „smlo“.
_POSSESSIVE_ENDINGS = ("ov", "in", "ův")
# Střídání souhlásek v kmeni: „matce“ a „matka“, „knize“ a „kniha“.
_CONSONANT_CLUSTERS = {"čt": "ck", "št": "sk"}
_FINAL_CONSONANTS = {"c": "k", "č": "k", "z": "h", "ž": "h"}


def stem(word: str) -> str:
    """'smlouvami' → 'smlouv'; slovo je malými písmeny."""
    stemmed = _without_possessive(_without_case(word))
    return _normalized(stemmed) if stemmed else stemmed


def _without_case(word: str) -> str:
    for min_length, endings in _CASE_ENDINGS:
        for ending in endings:
            if len(word) >= min_length and word.endswith(ending):
                return word[: -len(ending)]
    if len(word) >= _VOWEL_ENDING_MIN_LENGTH and word[-1] in _VOWEL_ENDINGS:
        return word[:-1]
    return word


def _without_possessive(word: str) -> str:
    if len(word) >= _POSSESSIVE_MIN_LENGTH and word.endswith(_POSSESSIVE_ENDINGS):
        return word[:-2]
    return word


def _normalized(word: str) -> str:
    for cluster, replacement in _CONSONANT_CLUSTERS.items():
        if word.endswith(cluster):
            return word[: -len(cluster)] + replacement
    if word[-1] in _FINAL_CONSONANTS:
        return word[:-1] + _FINAL_CONSONANTS[word[-1]]
    # Vkladné e: „domeček“ a „domečku“.
    if len(word) > 1 and word[-2] == "e":
        return word[:-2] + word[-1]
    # „dům“ a „domu“.
    if len(word) > 2 and word[-2] == "ů":
        return word[:-2] + "o" + word[-1]
    return word
