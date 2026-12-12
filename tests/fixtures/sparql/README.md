# Nahrané odpovědi SPARQL endpointu

Surová těla odpovědí z `https://opendata.eselpoint.gov.cz/sparql` na dotazy, které posílá `src/esbirka_catalog.py`. Soubory `oz_citation.json`, `oz_versions.json` a `oz_2026_fragments_excerpt.json` jsou nahrané 27. 11. 2026, ostatní 28. 11. 2026.

| Soubor | Dotaz | Úprava |
|---|---|---|
| `oz_citation.json` | `act` | žádná |
| `oz_versions.json` | `versions` | žádná (21 znění) |
| `oz_2026_fragments_excerpt.json` | `fragments` pro znění 2026-01-01 | oříznuto z 10 472 na 53 fragmentů |
| `oz_2026_footnotes_excerpt.json` | `fragments` pro znění 2026-01-01 | § 2544a a § 3015 s předky a poznámky pod čarou `ppc_1`, `ppc_2` (18 fragmentů) |
| `ustava_2026_fragments_excerpt.json` | `fragments` pro Ústavu (`sb/1993/1`), znění 2026-01-01 | hlavička s preambulí, Hlava první s názvem, Čl. 1 a Čl. 10a (26 z 459 fragmentů) |
| `sm_2000_1_versions.json` | `versions` pro `sm/2000/1` | žádná (jen vyhlášené znění) |
| `sm_2000_1_fragments.json` | `fragments` pro `sm/2000/1`, vyhlášené znění | žádná (49 fragmentů): sdělení MZV, v příloze `Block_Priloha_Norma` dohoda s preambulí, články 1–8 a podpisy |
| `dph_2026_attachments_excerpt.json` | `fragments` pro zákon o DPH (`sb/2004/235`), znění 2026-01-01 | přílohy č. 1 (body) a č. 2 (nadpis, tabulka, odstavce, písmena), 30 z 3 972 fragmentů |

Výřez `oz_2026_fragments_excerpt.json` obsahuje:

- hlavičku zákona, podpisy a jednu poznámku pod čarou,
- § 1 až § 3 (odstavce, písmena, odkazy `<a>`),
- § 30 s vlastním nadpisem, skupinový nadpis „Nezletilí“ a § 31 a § 32 pod ním,
- strukturní předky těchto paragrafů včetně jejich názvů.

Řádky ve výřezu záměrně nejsou v pořadí dokumentu, endpoint pořadí nezaručuje.

Výřez `oz_2026_footnotes_excerpt.json` obsahuje paragrafy, jejichž text odkazuje na poznámku pod čarou (`<a class="int_odkaz"><sup>N</sup>)</a>`), a obě poznámky OZ.

Výřezy obsahují vybrané uzly, všechny jejich potomky podle hierarchie, předky a názvy předků (`Nadpis_pod`). Cesta uzlu (`…/prilohy/priloha_2/…`) nemusí odpovídat stromu, výřez se proto řídí hierarchií.

## Cellar (EUR-Lex)

Surová těla odpovědí z `https://publications.europa.eu/webapi/rdf/sparql` na dotazy, které posílá `src/eurlex_catalog.py`, nahraná 11. 12. 2026. Metadata Cellaru jsou pod CC0.

| Soubor | Dotaz | Úprava |
|---|---|---|
| `cellar_acts.json` | `acts` pro 32014R0910 (eIDAS), 32022L2555 (NIS2), 32024R1183, 32022R2065 (DSA) a neexistující 32099R9999, s datem dokumentu; nahráno znovu 12. 12. 2026 | žádná (6 řádků: eIDAS a DSA mají dvě data vstupu v platnost, DSA i chybné 2022-02-17 před datem dokumentu 2022-10-19, neexistující akt žádný řádek) |
| `cellar_eidas_consolidated.json` | `consolidated_versions` pro 32014R0910 | žádná (26 řádků): znění 2014-09-17, 2024-05-20 (novela 32024R1183) a 2024-10-18 (novela 32022L2555 a předchozí znění), u každého akt sám a opravy `R(nn)` |
| `cellar_nis2_consolidated.json` | `consolidated_versions` pro 32022L2555 | žádná (10 řádků): jediné znění 2022-12-27 se směrnicí a jejími opravami |
