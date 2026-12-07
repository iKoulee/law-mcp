"""Analýza českého textu pro fulltextový index.

Tokenizéry LanceDB češtinu neskloňují, proto se text analyzuje už tady: indexer
uloží termy textu do sloupce, nad kterým LanceDB staví index jen dělením podle
mezer, a server stejně analyzuje dotaz. Text i dotaz tak projdou stejnou cestou.
"""

from __future__ import annotations

import re

from czech_stemmer import stem
from czech_text import fold

# Jméno analýzy v manifestu databáze. Jiná analýza dává jiné termy, takže index
# postavený s jednou nejde prohledávat dotazy analyzovanými druhou: změna analýzy
# je nové jméno a databáze se musí postavit znovu.
ANALYZER = "cs-light-1"

# Písmena a číslice; „§“, interpunkce a podtržítko slova oddělují.
_WORD = re.compile(r"[^\W_]+")


def search_terms(text: str) -> list[str]:
    """'Kupní smlouvy' → ['kupn', 'smlouv'].

    Stemmer dostane slovo ještě s diakritikou, protože podle ní rozezná víc koncovek;
    diakritika se odstraní až z kmene.
    """
    return [fold(stem(word)) for word in _WORD.findall(text.casefold())]
