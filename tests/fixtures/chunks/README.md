# Výřezy chunků občanského zákoníku

Chunky `sb/2012/89` převzaté beze změny z výstupů chunkerů v `docs/legal/chunked/`. Testy `indexer.py` je používají jako realistický vstup.

| Soubor | Zdroj | Paragrafy |
|---|---|---|
| `oz_docx_excerpt.json` | `2012_89_2026-01-01_chunks.json` (`chunker.py`) | § 1, § 2, § 2079, § 3081 |
| `oz_esbirka_excerpt.json` | `esbirka_2012_89_chunks.json` (`chunker_esbirka.py`) | § 1, § 2, § 2079, § 3081 |

§ 3080 (seznam zrušených předpisů, 48 tisíc znaků) je vynechán kvůli velikosti. Testy přeskakování a zkracování si dlouhé paragrafy skládají samy.

§ 3081 z docx obsahuje i podpisy a poznámky pod čarou (vada `chunker.py`), e-Sbírka má jen text paragrafu. Oba soubory mají stejná `id` (`oz_§_1`…).
