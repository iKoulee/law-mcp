# Výřezy balíků Formexu 4 z Cellaru

Soubory balíků, které Cellar vydá na `GET https://publications.europa.eu/resource/celex/<CELEX>` s `Accept: application/zip;mtype=fmx4` a `Accept-Language: ces` (viz `src/eurlex_download.py`), stažené 12. 12. 2026. Testy z nich skládají zip funkcí `formex_zip` z `tests/conftest.py`. Výřezy jsou zkrácené elementovým stromem (`xml.etree.ElementTree`), takže z nich zmizely instrukce zpracování (`<?PAGE …?>`, `<?CLG.MDFO …?>`), které parser stejně zahazuje.

| Adresář | CELEX | Úprava |
|---|---|---|
| `eidas_oj/` | `32014R0910`, text nařízení eIDAS v Úředním věstníku | deskriptor s hlavním souborem a přílohami I a II (z šesti souborů balíku); v hlavním souboru z preambule první `VISA` a body odůvodnění 1–3 (bod 3 s poznámkou pod čarou), z normativní části kapitola I s články 1 a 2 (čl. 2 odst. 4 s poznámkou); přílohy I a II celé (I s pomlčkovým seznamem v písmenu b) |
| `eidas_consolidated/` | `02014R0910-20241018`, konsolidované znění eIDAS ke 18. 10. 2024 | deskriptor celý; v hlavním souboru bez `FAM.COMP` (seznam novel a oprav), z kapitoly I články 1 a 2, z kapitoly II oddíl 1 s článkem 5a, z příloh jen příloha II |

Zdroj: EUR-Lex, © Evropská unie, <https://eur-lex.europa.eu>. Texty v Úředním věstníku se opakovaně používají podle rozhodnutí Komise 2011/833/EU, konsolidovaná znění podle licence CC BY 4.0; výřezy jsou zkrácené, jinak nezměněné. Autentický je jen text zveřejněný v Úředním věstníku.
