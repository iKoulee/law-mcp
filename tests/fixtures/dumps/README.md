# Výřezy hromadných dumpů e-Sbírky

Záznamy převzaté z dumpů `001PravniAktZneni.json.gz`, `003PravniAktZneniFragment.json.gz` a `004PravniAktFragment.json.gz` (<https://opendata.eselpoint.gov.cz/datove-sady-esbirka/>, vygenerované 2. 12. 2026) a `007PravniAktKonsolidacniVazba.json.gz` a `008PravniAktOdkaz.json.gz` (vygenerované 11. 12. 2026). Tvar souboru odpovídá dumpu: objekt s polem `položky`, bez komprese. Výřez 001 má záznamy odsazené jako v originále, výřezy 003 a 004 jsou zapsané znovu (odsazení dvěma mezerami), obsah záznamů je beze změny.

| Soubor | Obsah | Úprava |
|---|---|---|
| `versions_excerpt.json` | 13 záznamů znění | seznam fragmentů OZ oříznutý na prvních 60 IRI |
| `nodes_excerpt.json` | 85 uzlů stromu znění (dump 003) | všech 49 uzlů smlouvy 1/2000 Sb. m. s. (dokument 219539), všech 33 uzlů 136/2015 Sb. ve stavu `PUBLIKOV` (dokument 2079125) a první 3 uzly téhož znění ve stavu `DEPUBLIK` (dokument 2079113) |
| `texts_excerpt.json` | 82 textů fragmentů (dump 004) | texty všech uzlů z `nodes_excerpt.json` (uzly `DEPUBLIK` sdílejí texty s `PUBLIKOV`) |
| `references_excerpt.json` | 45 odkazů (dump 008) | všech 40 odkazů ze znění smlouvy 1/2000 Sb. m. s. (dokument 219539) a 136/2015 Sb. ve stavech `PUBLIKOV` a `DEPUBLIK` (dokumenty 2079125 a 2079113) a pět jednotlivých odkazů jiných aktů (id 20606921, 41854483, 104096, 42193263, 222484); zapsané znovu s odsazením dvěma mezerami |
| `links_excerpt.json` | 23 konsolidačních vazeb (dump 007) | všechny vazby novel 460/2016 Sb. na § 115, § 164 a § 3025 OZ, 111/2018 Sb. na § 2549a a 268/2025 Sb. na § 757 OZ a čtyři jednotlivé vazby (id 993408, 573670, 648439, 917164); zapsané znovu s odsazením dvěma mezerami |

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

Výřezy 003 a 004 čtou testy úložiště fragmentů (`tests/test_esbirka_fragment_store.py`). Strom smlouvy 1/2000 složený z nich se shoduje se stromem z nahrané odpovědi SPARQL (`tests/fixtures/sparql/sm_2000_1_fragments.json`).

Výřez 007 čtou testy katalogu aktů (`tests/test_esbirka_act_dump.py`). Ukazuje tvary vazeb, ze kterých vzniká historie jednotek: zrušení celého paragrafu (§ 115, `ZRUSCAST` se zdrojem na cestě paragrafu), zrušení odstavce (§ 164), změnu odstavce (§ 3025), vložení celého paragrafu (§ 2549a, `VKLADA` s cílem na cestě paragrafu), patnáct vazeb jedné novely na jeden paragraf v jeden den (§ 757, i s `VKLADA` na fragment přímo pod paragrafem), opravu (`OPRAVRED`), vazbu na poznámku pod čarou, vazbu aktu na sebe samého (221/2003 Sb.) a vazbu na přílohu `priloha_0`.

Výřez 008 čtou testy odkazů (`tests/test_esbirka_reference_dump.py`) a importu (`tests/test_esbirka_load.py`). Odkazy ze znění výřezů 003 a 004 ukazují: odkaz článku na jiný článek (`INTUSTAN`), odkaz článku na vlastní odstavec (cíl uvnitř zdrojové jednotky), zdroj mimo jednotku (úvodní věta `norma/frag_…`, `prefix`), odkaz přílohy na zákony jako celek (`JINYPRED`, tentýž zákon víckrát a v různých zněních) a paragrafu na přílohu. Jednotlivé odkazy: na ustanovení jiného aktu (`JINEUSTAN`, 20606921), na prováděcí předpis (`PROVADECI`, 41854483), na vlastní poznámku pod čarou (`POZNAMKA`, 104096), na předpis EU jako celek (`PREDPEU`, 42193263) a na článek předpisu EU (`JINEUSTAN_EU`, 222484).
