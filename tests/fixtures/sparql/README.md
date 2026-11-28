# Nahrané odpovědi SPARQL endpointu

Surová těla odpovědí z `https://opendata.eselpoint.gov.cz/sparql` na dotazy, které posílá `src/esbirka_catalog.py`. Výřezy z OZ jsou nahrané 27. 11. 2026, ostatní 28. 11. 2026.

| Soubor | Dotaz | Úprava |
|---|---|---|
| `oz_citation.json` | `act_citation` | žádná |
| `oz_versions.json` | `versions` | žádná (21 znění) |
| `oz_2026_fragments_excerpt.json` | `fragments` pro znění 2026-01-01 | oříznuto z 10 472 na 53 fragmentů |
| `oz_2026_footnotes_excerpt.json` | `fragments` pro znění 2026-01-01 | § 2544a a § 3015 s předky a poznámky pod čarou `ppc_1`, `ppc_2` (18 fragmentů) |

Výřez `oz_2026_fragments_excerpt.json` obsahuje:

- hlavičku zákona, podpisy a jednu poznámku pod čarou,
- § 1 až § 3 (odstavce, písmena, odkazy `<a>`),
- § 30 s vlastním nadpisem, skupinový nadpis „Nezletilí“ a § 31 a § 32 pod ním,
- strukturní předky těchto paragrafů včetně jejich názvů.

Řádky ve výřezu záměrně nejsou v pořadí dokumentu, endpoint pořadí nezaručuje.

Výřez `oz_2026_footnotes_excerpt.json` obsahuje paragrafy, jejichž text odkazuje na poznámku pod čarou (`<a class="int_odkaz"><sup>N</sup>)</a>`), a obě poznámky OZ.
