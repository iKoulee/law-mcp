# Výřezy hromadných dumpů e-Sbírky

Záznamy převzaté z dumpu `001PravniAktZneni.json.gz` (<https://opendata.eselpoint.gov.cz/datove-sady-esbirka/>, vygenerovaný 2. 12. 2026). Tvar souboru odpovídá dumpu: objekt s polem `položky`, záznamy odsazené jako v originále, bez komprese.

| Soubor | Obsah | Úprava |
|---|---|---|
| `versions_excerpt.json` | 13 záznamů znění | seznam fragmentů OZ oříznutý na prvních 60 IRI |

Záznamy:

| Akt | Znění | Proč |
|---|---|---|
| 621/1919 Sb. | konsolidované 1919-11-28 | čistá novela (`CISTNOV`), články s vnořenými paragrafy |
| 14/1921 Sb. | vyhlášené + dvě konsolidovaná | zrušený akt (`metadata-datum-zrušení` 1953-01-01) |
| 1/2000 Sb. m. s. | vyhlášené | smlouva, jen vyhlášené znění, 8 článků |
| 89/2012 Sb. (OZ) | 2026-01-01 a 2027-01-01 | účinné a budoucí znění; seznam fragmentů oříznutý (13 paragrafů) |
| 136/2015 Sb. | 2026-10-31 třikrát | stejné IRI ve stavech `PUBLIKOV`, `DEPUBLIK` a `STORNO`; 3 paragrafy a 2 přílohy |
| 10/2024 Sb. | vyhlášené + dvě konsolidovaná | čistá novela nařízení vlády |

Testy tvaru (`tests/test_esbirka_version_dump.py`) i CLI rozsahu (`tests/test_esbirka_scope.py`, soubor si zkomprimuje do `tmp_path`) z tohoto výřezu čtou. K 2. 12. 2026 jsou v rozsahu tři akty (OZ, smlouva 1/2000, 136/2015) se 16 paragrafy, 8 články a 2 přílohami v účinných zněních a jedno budoucí znění OZ s 13 paragrafy.
