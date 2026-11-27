# Nahrané odpovědi SPARQL endpointu

Surová těla odpovědí z `https://opendata.eselpoint.gov.cz/sparql` na dotazy, které posílá `src/chunker_esbirka.py`. Nahráno 27. 11. 2026 pro občanský zákoník (`sb/2012/89`).

| Soubor | Dotaz | Úprava |
|---|---|---|
| `oz_citation.json` | `fetch_act_citation` | žádná |
| `oz_versions.json` | `fetch_versions` | žádná (21 znění) |
| `oz_2026_fragments_excerpt.json` | `fetch_fragments` pro znění 2026-01-01 | oříznuto z 10 472 na 53 fragmentů |

Výřez stromu fragmentů obsahuje:

- hlavičku zákona, podpisy a jednu poznámku pod čarou,
- § 1 až § 3 (odstavce, písmena, odkazy `<a>`),
- § 30 s vlastním nadpisem, skupinový nadpis „Nezletilí“ a § 31 a § 32 pod ním,
- strukturní předky těchto paragrafů včetně jejich názvů.

Řádky ve výřezu záměrně nejsou v pořadí dokumentu, endpoint pořadí nezaručuje.
