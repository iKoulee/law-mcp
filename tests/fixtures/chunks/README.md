# Výřezy chunků občanského zákoníku

Chunky `sb/2012/89` převzaté z výstupů chunkerů, které byly v `docs/legal/chunked/` do fáze 8 (zůstaly v historii gitu a ve větvi `legacy`). Testy `indexer.py` je používají jako realistický vstup.

| Soubor | Zdroj | Formát | Paragrafy |
|---|---|---|---|
| `oz_esbirka_excerpt.json` | `esbirka_2012_89_chunks.json` (`chunker_esbirka.py`) | soubor chunků s popisem aktu a znění (`chunk_file.py`) | § 1, § 2, § 2079, § 3081 |
| `oz_docx_excerpt.json` | `2012_89_2026-01-01_chunks.json` (`chunker.py`) | starý formát: holý seznam chunků | § 1, § 2, § 2079, § 3081 |

`oz_esbirka_excerpt.json` je vstup, který indexer přijímá. `id` chunku je znění a cesta uzlu (`cz/sb/2012/89/2026-01-01/dokument/norma/…/par_1`), datum stažení je 2026-11-29.

`oz_docx_excerpt.json` slouží jako ukázka starého formátu, který indexer odmítá. Vznikl chunkerem z docx (`chunker.py`, odstraněný ve fázi 8); § 3081 v něm obsahuje i podpisy a poznámky pod čarou (vada toho chunkeru).

§ 3080 (seznam zrušených předpisů, 48 tisíc znaků) je vynechán kvůli velikosti. Testy přeskakování a zkracování si dlouhé paragrafy skládají samy.
