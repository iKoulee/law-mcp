# Rozšíření na celou Sbírku zákonů přes e-Sbírku

Stav k 13. 12. 2026. Dokument shrnuje, na čem jsme se dohodli, co je ověřeno na datech, co zůstává otevřené a jaké úkoly z toho plynou. Pravidla vývoje (TDD, SOLID, Clean Code) jsou v `CLAUDE.md`.

## Cíl

Rozšířit Law MCP server z devíti ručně stažených předpisů na celou Sbírku zákonů a mezinárodních smluv, se zdrojem v otevřených datech e-Sbírky a s mechanismem pro dotahování nové legislativy.

## Dohodnutá rozhodnutí

| Oblast | Rozhodnutí |
|---|---|
| Zdroj dat | Jen otevřená data e-Sbírky. REST API nepoužíváme, protože vyžaduje registraci přes datovou schránku. |
| Rozsah | Sbírka zákonů a mezinárodní smlouvy. Z evropského práva ručně vedený seznam aktů z EUR-Lex (`eurlex_acts.toml`) v českých konsolidovaných zněních, ne celé právo EU (rozhodnuto 9. 12. 2026 s plánem fáze 9). |
| Rozsah Sbírky | Právní předpisy a mezinárodní akty sbírek `sb` a `sm` včetně smíšených novel. Bez čistých novel, oznámení, sdělení mimo mezinárodní akty, nálezů Ústavního soudu a úplných znění. Rozhodnuto 13. 12. 2026 (otevřená otázka 7). |
| Celý text | Znění bez paragrafu, článku a přílohy (smlouvy, sdělení ke smlouvám, několik starých vyhlášek) dostane jednotku „celý text“ místo vynechání. Rozhodnuto 13. 12. 2026 (otevřená otázka 8), zavede ji krok 10.9. |
| Zdroj práva EU | Cellar Úřadu pro publikace bez registrace: metadata přes SPARQL (`https://publications.europa.eu/webapi/rdf/sparql`, dotazy vždy ukotvené na přesný CELEX), texty jako Formex 4 (zip) přes content negotiation na `http://publications.europa.eu/resource/celex/<CELEX>`. Ne XHTML a ne stránky `eur-lex.europa.eu` (robots.txt žádá 10 s mezi požadavky). Stahuje se po jednom požadavku a do cache, datovaný CELEX se nemění. Rozhodnuto 9. 12. 2026. |
| Znění EU | Konsolidované znění účinné ke dni a všechna pozdější; text z Úředního věstníku (`…/oj`, vyhlášené znění) jen u aktu bez konsolidovaného znění. Konsolidované znění končí den před začátkem dalšího. Autentický je jen text v Úředním věstníku, server to u aktů EU uvádí. Rozhodnuto 9. 12. 2026. |
| Odůvodnění EU | Body odůvodnění z textu v Úředním věstníku se připojí ke každému znění aktu jako jednotka nového druhu `oduvodneni` („bod 12 odůvodnění“); konsolidovaná znění je nemají. Vektor se díky stejnému otisku spočítá jednou. Rozhodnuto 9. 12. 2026. |
| Identita EU | `act_id` z ELI díla (`eu/reg/2014/910`, `eu/dir/2022/2555`), znění `…/2024-10-18`, text z Úředního věstníku `…/oj`; `source_system` `eurlex`, `source_key` CELEX, bez sbírky; citace z českého názvu („nařízení (EU) č. 910/2014“, „nařízení (EU) 2024/1183“). Chunk: znění + id pododdílu (`/art_5a`, `/anx_I`, `/rct_12`). Rozhodnuto 9. 12. 2026. |
| Licence EU | Právní dokumenty podle rozhodnutí 2011/833/EU, konsolidovaná znění CC BY 4.0 (uvést zdroj a změny), metadata CC0. Server u aktů EU uvádí zdroj, licenci a převod z Formexu. Ověřeno 9. 12. 2026. |
| Katalog po zdrojích | Katalog aktů a novel nahrazuje každý zdroj jen svůj (novela patří zdroji, jehož katalog vede měnící nebo měněný akt), indexer přijme víc `--catalog` a `--acts`. Bez změny schématu, aby se celá Sbírka nemusela přepočítat. Rozhodnuto 9. 12. 2026. |
| Aktualizace | Nejdřív ruční spuštění detekce změn, přibližně jednou měsíčně. Timer až později. Obsah změněných znění se bere z celých dumpů 001, 003 a 004, ne přes SPARQL (rozhodnuto 4. 12. 2026, viz Aktualizace). |
| Embeddingy | Zbavit se závislosti na externím kontejneru s Ollamou. Výchozí je embedding v procesu (schváleno 1. 12. 2026 s plánem fáze 3). Ollama zůstává volitelným backendem i po migraci (rozhodnuto 9. 12. 2026 s fází 8). |
| Embedding model | `BAAI/bge-m3` v revizi `5617a9f61b028005a4858fdac845db406aefb181`, bez prefixů. Rozhodnuto 2. 12. 2026 podle měření (viz Výsledky měření a Rozhodnutí o modelu). |
| Běhové prostředí modelu | Torch přes sentence-transformers pro indexování i pro server, tedy jedno prostředí pro oboje. ONNX Runtime zůstává volitelným backendem. Rozhodnuto 2. 12. 2026. |
| Dělení dlouhých jednotek | Limit `--max-chars` zůstává 8 000 znaků. Rozhodnuto 2. 12. 2026 po měření limitů 4 000, 2 000 a 1 000 znaků, které kvalitu hledání nezměnily (viz Limit `--max-chars`). |
| Balení | Celý projekt do vlastního kontejneru. Image nese kód a model, databáze žije ve volume `/data`. Dvě varianty z jednoho Dockerfile: `cpu` (torch bez knihoven CUDA; server a měsíční aktualizace) a `cuda` (prvotní indexování na GPU). Rozhodnuto 8. 12. 2026 (viz Kontejner). |
| Transport v kontejneru | Dlouho běžící server přes `streamable-http`, `sse` zůstává, stdio funguje i v kontejneru (`docker run -i`). Ochrana proti DNS rebinding zůstává zapnutá i při `--host 0.0.0.0`, další jména povolí `--allowed-host`. Rozhodnuto 8. 12. 2026. |
| Naplnění a aktualizace | Jeden příkaz `law_update.py` (stažení dumpů, import, chunk, katalogy, indexer) pro prvotní naplnění i měsíční aktualizaci, v Pythonu pod TDD, ne shell skript. Rozhodnuto 8. 12. 2026. |
| Knihovny backendu | Zůstávají volitelné (extra `sentence-transformers`), aby CI a testy nemusely instalovat torch; image je instaluje vždy. Variantu torch vybírá extra `cpu` nebo `cuda`. Rozhodnuto 8. 12. 2026. |
| Provoz | Databáze běží v první řadě lokálně. Sdílení image v registru je možnost do budoucna. |
| Python | Zůstává 3.14. Ověřeno 28. 11. 2026: všichni kandidáti na embedding v procesu mají pro cp314 binární wheely na linux x86_64 i aarch64 (viz níže). |
| Kvalita | Vývoj podle TDD, kód podle SOLID a Clean Code. |
| Úložiště | Dvě úložiště v jednom adresáři: SQLite (`metadata.sqlite`, stdlib `sqlite3`) pro manifest, akty a znění, LanceDB pro chunky s vektory a se sloupci pro filtr. Rozhodnuto 30. 11. 2026; SQLite dostalo přednost před DuckDB, protože je ve standardní knihovně. |
| Rozsah indexu | Index přijímá jen soubory chunků s popisem aktu a znění: z e-Sbírky a od fáze 9 z Formexu (`chunker_eurlex.py`). Rozhodnuto 30. 11. 2026. `chunker_html.py`, `docs/legal/html/` a `beautifulsoup4` byly odstraněny 12. 12. 2026 (rozhodnuto 9. 12. 2026); zůstávají v historii gitu. |
| Stará pipeline z docx | Odstraněna 9. 12. 2026 (fáze 8): `chunker.py`, zdrojové docx v `docs/legal/docx/`, celý `docs/legal/chunked/` a závislost `python-docx`. Předpisy, které z docx vznikaly, jsou v databázi celé Sbírky z e-Sbírky. Pipeline i starou databázi obsluhuje větev `legacy` (`v0.1.0`); typ `Chunk` přešel do `src/chunk.py`. |
| Vyhledávání | Vedle vektorového hledání umí server fulltextové a hybridní (fulltext + vektory). Rozhodnuto 1. 12. 2026, zavedeno 7. 12. 2026. Výchozí zůstává vektorové: na sadě v1 je nejlepší (rozhodnuto 7. 12. 2026 podle měření, viz Způsoby hledání). |
| ANN index | `IVF_SQ` (skalární kvantizace) s přepočtem pětinásobku kandidátů plnými vektory. Na tabulce velikosti Sbírky najde stejných prvních 20 chunků jako přesné hledání za 12 ms místo 730 ms. Rozhodnuto 7. 12. 2026, `IVF_PQ` ztrácel třetinu až dvě třetiny výsledků. |
| Historie v indexu | Znění, které vypadne z rozsahu (novela ukončila jeho účinnost, akt byl zrušen), v indexu zůstává s platností podle e-Sbírky. Smaže se jen znění, které e-Sbírka přestala vést jako vyhlášené. Rozhodnuto 4. 12. 2026; filtr podle účinnosti patří serveru (fáze 6). |
| Fáze 6 ve dvou částech | První část: bezpečné filtry, akt podle citace, účinnost k datu, výpis podle jednotek e-Sbírky, nástroje pro dohledání aktu, členění a změny, hledání za abstrakcí (zatím jen vektorové). Druhá část: fulltext, hybrid, způsob hledání ve vyhodnocení, reranker, ANN a katalog všech aktů. Rozhodnuto 6. 12. 2026. |
| Stará databáze | Server čte jen databázi s manifestem v aktuálním schématu. Databázi bez manifestu (stávající `law_db` z docx) odmítne a poradí ji postavit znovu; obsluhuje ji větev `legacy` (`v0.1.0`). Rozhodnuto 6. 12. 2026. |
| Názvy aktů a členění | Akt nese název z dumpu 001 (`akt-název-vyhlášený`) a zkratky z `aliases.toml`, které indexer přenese do metadat. Členění každého znění (části, hlavy, díly… s rozsahem jednotek) je v metadatech. Katalog všech aktů včetně novel (varianta C) je od 7. 12. 2026 v metadatech (viz Katalog všech aktů). Rozhodnuto 6. 12. 2026. |
| Fáze 10 | Historie změn po ustanoveních (dump 007), odkazy mezi ustanoveními (dump 008), historie znění starší než první naplnění a otevřené drobnosti. Hloubka historie znění a zrušené akty se rozhodnou po měření. Nové údaje v `metadata.sqlite` přibývají revizemi metadat, bez zvýšení `SCHEMA_VERSION` a bez přepočtu vektorů. Rozhodnuto 13. 12. 2026 s plánem fáze 10 (viz Úkoly, 10). |

## Návrhy, které ještě nejsou potvrzené

- **Vektorizovat jen účinná a už vyhlášená budoucí znění**, metadata držet pro všechno. Novely samotné a zrušené předpisy nevektorizovat. Platí pro výběr nových znění; znění, které už v indexu je, tam zůstává jako historie (rozhodnuto 4. 12. 2026).
- **Účinnost řešit filtrem při dotazu:** chunk nese platnost od/do a server filtruje k dnešnímu datu. Budoucí znění jsou v datech předem, takže denní přepínání účinnosti není potřeba a měsíční synchronizace stačí.
- **Snímek databáze jako samostatný artefakt** s manifestem (model, dimenze, datum dat, verze schématu) pro případné sdílení.
- **Reranker** jako druhý krok hledání: model, který čte dotaz a ustanovení pohromadě a přeřadí kandidáty z prvního kroku. Zavede se, jen když jeho přínos obhájí měření. Změřeno 7. 12. 2026: přínos malý, cena na CPU neúnosná. Rozhodnuto 13. 12. 2026 nezavádět (viz Způsoby hledání).
- **Filtry podle typu aktu.**
- **Úřední list** (`ul0`, `ul1`) ve výchozím stavu nevektorizovat.

## Co je ověřeno na datech

Zdroje:

- Hromadné dumpy: <https://opendata.eselpoint.gov.cz/datove-sady-esbirka/> (JSON a JSON-LD, gzip, generované každou noc, vždy plný stav).
- SPARQL endpoint: <https://opendata.eselpoint.gov.cz/sparql> (bez registrace).
- Příručka: <https://opendata.eselpoint.gov.cz/dokumentace/Prirucka_OpenData_e-Sbirka.htm>

Podstatné datové sady:

| Sada | Velikost (gz) | Obsah |
|---|---|---|
| 002 PravniAkt | 5,2 MB | seznam aktů |
| 001 PravniAktZneni | 171 MB | všechna znění všech aktů, účinnost od/do |
| 003 PravniAktZneniFragment | 1,2 GB | strom fragmentů každého znění |
| 004 PravniAktFragment | 508 MB | texty fragmentů |
| 007 PravniAktKonsolidacniVazba | 19 MB | vazby novela → novelizovaný akt |
| 008 PravniAktOdkaz | 316 MB | odkazy mezi ustanoveními |

Zjištění ze SPARQL endpointu:

- Počty aktů podle sbírky: `sb` 31 228, `sm` (Sb. m. s.) 2 264, `ul1` 9 898, `ul0` 2 723.
- Každé znění je strom fragmentů (část, hlava, díl, oddíl, pododdíl, paragraf, odstavec, písmeno, bod). Pořadí dává cesta v hierarchii.
- Nezměněný text má napříč zněními stejné ID fragmentu. Ověřeno na § 6 odst. 1 OZ ve zněních 2014, 2024 a 2026.
- Budoucí znění jsou v datech předem (OZ má znění účinné od 1. 1. 2027).
- Texty obsahují inline značky `<var>`, `<a>`, `<sup>`, `<br>`.
- Celé znění OZ (10 472 fragmentů) se stáhne jedním dotazem za 2 sekundy. Plošný filtr přes všechna data po 60 sekundách vypršel, endpoint se tedy hodí na dotazy na jeden akt, ne na hromadné stahování.
- Mezinárodní smlouvy mají strukturovaný text, člení se ale na články (`Clanek`) a vlastní text smlouvy je v příloze sdělení (`Block_Priloha_Norma`). Ta obsahuje název smlouvy (`Nadpis`), preambuli, články a podpisy (`Postfix`). Smlouvy mají jen vyhlášené znění (`…/0000-00-00`).
- Preambule je souvislá řada sourozenců typu `Preambule`, u Ústavy v hlavičce (`Virtual_Prefix`), u smlouvy v `Block_Priloha_Norma`.
- Přílohy: `Virtual_Prilohy` > `Block_Priloha` > `Hlavicka_priloha` (citace „Příloha č. N“) a pod ní obsah. Název přílohy je přímo pod hlavičkou, a to jako `Nadpis` (zákon o DPH) nebo `Nadpis_nad` (NV 361/2007). Hlouběji jsou nadpisy tabulek, tabulky (`Tabulka`, HTML `<table>`), části (`Cast`), poznámky (`Poznamka`) a vzorce v MathML (`Obecny_text`).
- Cesta uzlu nemusí odpovídat stromu: obsah přílohy má cestu `…/prilohy/priloha_N/…`, kdežto blok přílohy `…/prilohy/frag_…`. Strom dává jen hierarchie.
- Poznámky pod čarou jsou fragmenty `PPC` s cestou `…/poznamkypodcarou/ppc_N`. Text na ně odkazuje značkou `<a class="int_odkaz"><sup>N</sup>)</a>`.

Tvar dumpů, licence, počty jednotek v rozsahu a skládání znění z dumpů jsou ověřené ve fázi 4, viz [Výsledky průzkumu dumpů](#výsledky-průzkumu-dumpů).

Neověřeno:

- Stabilita identifikátorů fragmentů. Záznamy datových sad v NKOD (stav 2. 12. 2026) uvádějí, že se identifikátory fragmentů a struktura dat mohou měnit do 15. 1. 2027, a produkční napojení doporučují až potom.
- Limity SPARQL endpointu (počet řádků, četnost dotazů) a jeho aktuálnost vůči dumpům.
- Spolehlivost SPARQL endpointu. 30. 11. 2026 kolem 14:00 vracel pro fragmenty kteréhokoli znění nula řádků: uzly znění v něm byly, texty fragmentů k nim ne (dotaz na fragment 922086447 z OZ nevrátil nic). Krátce po půlnoci téhož dne vrátil celé znění OZ. Příčina není známá. Chunker takové znění od 1. 12. 2026 odmítne, stejně jako znění, jehož fragmenty přijdou všechny bez textu. Odpověď, kterou endpoint potichu ořízne na limitu řádků, rozpoznat neumí.
- Zda v e-Sbírce existují znění, která žádný text nemají (například starší předpisy bez digitalizovaného textu). Odpověď na ně vypadá stejně jako výpadek endpointu, katalog proto odmítne obojí a hláška připouští obě příčiny. Mezi 8 484 zněními v rozsahu k 2. 12. 2026 takové v dumpech není (viz Složení znění z dumpů); mimo rozsah to ověřené není. Hromadné naplnění takové znění přeskočí a nahlásí.

### Závislosti pro embedding na Pythonu 3.14

Ověřeno 28. 11. 2026 přes PyPI a `uv pip compile --python-version 3.14 --only-binary :all:` pro `x86_64-manylinux_2_28` i `aarch64-manylinux_2_28`. Současné závislosti se spolu se všemi kandidáty vyřeší bez kompilace ze zdrojů:

| Balíček | Verze | Wheel pro cp314 |
|---|---|---|
| torch (CPU index) | 2.15.0+cpu | ano |
| onnxruntime | 1.32.0 | ano |
| sentence-transformers | 6.3.0 | čistý Python |
| fastembed | 0.9.1 | čistý Python, závislosti (py-rust-stemmers, mmh3, pillow) mají wheely |
| tokenizers, safetensors | 0.23.3, 0.8.0 | abi3 |
| lancedb, pylance, pyarrow, numpy | 0.41.0, 14.0.3, 26.0.1, 2.5.5 | ano |

V `pyproject.toml` jsou od fáze 3 jako volitelné závislosti: extra `sentence-transformers` (přináší torch) a extra `onnx` (onnxruntime, tokenizers). `fastembed` přidaný není. Pro kontejner (fáze 7) je potřeba brát torch z CPU indexu `https://download.pytorch.org/whl/cpu`, jinak image naroste o knihovny CUDA (v instalaci z PyPI zabírají 4 GB, viz Výsledky měření).

## Výsledky chunkeru e-Sbírky

`src/chunker_esbirka.py` skládá chunky ze SPARQL endpointu, `tools/compare_chunks.py` je porovnával s chunky z docx (ty jsou od fáze 8 jen v historii gitu a ve větvi `legacy`). Jednotkou chunku je paragraf, článek, preambule nebo příloha. Dlouhé jednotky se dělí na části po odstavcích.

Ověřeno 28. 11. 2026 na zněních ze stejného dne, jako mají soubory v `docs/legal/chunked/` (od fáze 8 jen v historii gitu a ve větvi `legacy`):

| Předpis | Znění | § docx / e-Sbírka | Shodný text | Shodný nadpis | Shodná hierarchie |
|---|---|---|---|---|---|
| 300/2008 | 2026-01-01 | 40 / 40 | 35 | 39 | 40 |
| 89/2012 (OZ) | 2026-01-01 | 3 106 / 3 106 | 3 105 | 3 106 | 0 |
| 90/2012 (ZOK) | 2024-07-19 | 791 / 791 | 689 | 790 | 566 |
| 67/2013 | 2026-01-01 | 19 / 19 | 17 | 19 | 19 |
| 297/2016 | 2023-04-01 | 22 / 22 | 16 | 22 | 22 |
| 250/2017 | 2023-04-01 | 27 / 27 | 22 | 27 | 27 |
| 12/2020 | 2025-11-01 | 57 / 47 | 39 z 47 | 45 z 47 | 47 z 47 |
| 269/2021 | 2026-01-01 | 72 / 72 | 66 | 72 | 71 |

Všechny prověřené rozdíly jsou vady `chunker.py`, které obsahoval index z docx (chunker je od fáze 8 odstraněný):

- **Skupinové nadpisy:**
  - Nadpis nad skupinou paragrafů se lepí na konec textu předchozího paragrafu (100 § v ZOK, dále např. § 8 a § 14b zákona 300/2008, § 9 a § 9p zákona 12/2020).
  - Jinde se lepí do názvu oddílu v hierarchii (865 § v OZ).
- **Poslední paragraf** přibírá podpisy a poznámky pod čarou (§ 3081 OZ, § 786 ZOK, § 15 zákona 67/2013).
- **Pododdíl přepisuje oddíl** v hierarchii (1 535 § v OZ).
- **Chybí označení části** („ČÁST PRVNÍ“) v hierarchii OZ.
- **§ 255 ZOK:** nerozpoznaný nadpis zůstal v textu.
- **Paragrafy citované v novelizační části** považuje za paragrafy předpisu. U zákona 12/2020 jsou § 6h–6q z části třetí (změna zákona o informačních systémech veřejné správy) navíc.

Akty mimo docx:

| Předpis | Znění | Chunky |
|---|---|---|
| Ústava 1/1993 | 2026-01-01 | preambule + 114 článků |
| 1/2000 Sb. m. s. (dohoda s Tuniskem) | vyhlášené | preambule + 8 článků, hierarchie = název dohody |
| 235/2004 (DPH) | 2026-01-01 | 353 § + 6 příloh, 6 jednotek rozdělených |
| vyhláška 259/2012 | 2024-07-01 | 29 § |
| NV 361/2007 | 2026-09-01 | 65 § + 9 příloh, 5 jednotek rozdělených |

`docs/legal/chunked/esbirka_2012_89_chunks.json` (odstraněný ve fázi 8) byl od 30. 11. 2026 ve formátu 2 (viz Datový model): 3 112 chunků, které se od souboru před změnou identity liší jen v `id`. § 3080 je rozdělený na 7 částí a 304 paragrafů má přenesený skupinový nadpis. Ostatní výstupy z tabulek výše vznikly ve starém formátu a v repozitáři nejsou. Od 1. 12. 2026 je ve formátu 2 ještě jedenáct předpisů v korpusu `evaluation/corpus/v1/` (viz Vyhodnocení modelů).

Omezení:

- Nadpis vnořený hlouběji v paragrafu se zahodí (není nadpisem ani součástí textu). Ve stromech OZ, Ústavy, zákona o DPH, NV 361/2007 a smlouvy 1/2000 se nevyskytuje.
- Dosah skupinového nadpisu a přenos vlastního nadpisu na další paragrafy jsou heuristiky (viz otevřená otázka 4). Mimo OZ a ZOK přenos občas přiřadí nadpis, který k paragrafu nepatří. Známé případy řeší opravy dat (viz níže).
- **Fragment delší než limit se dělí po řádcích.** Jde hlavně o velké tabulky v přílohách: tabulka PEL v příloze č. 2 NV 361/2007 má 32 tisíc znaků a dělí se na 5 částí. Každá část tabulky začíná jejím záhlavím (úvodní řádky jen s buňkami `<th>`). Zalomení uvnitř buňky je mezera, aby řádek tabulky zůstal jedním řádkem textu. Tím se změnil text příloh NV 361/2007 a přílohy č. 3 zákona o DPH.
  - Celý zůstane jen řádek delší než limit. V ověřených datech žádný není.
  - Nadpis nad tabulkou může zůstat v samostatné krátké části, když se k první části tabulky nevejde (příloha č. 2 NV 361/2007: „ČÁST A Seznam chemických látek…“, 193 znaků).
  - Každá část tabulky nese všechny poznámky pod čarou, na které tabulka odkazuje. Odkazy se zjišťují z markupu celého fragmentu, ne po řádcích.
- **Poznámky pod čarou se do limitu části nepočítají.** Embed text pak může limit přesáhnout (§ 1 NV 361/2007 a příloha č. 3 zákona o DPH). Indexer od fáze 3 nezkracuje; text nad svůj kontext zkrátí model, a to od konce, takže přijde o konec poznámek, ne o text ustanovení.
- Úvodní text sdělení MZV ke smlouvě (datum podpisu, vstup v platnost) není v žádném chunku, když sdělení nese i smlouvu s články, protože neleží v článku ani v preambuli. Sdělení bez článků je od kroku 10.9 jednotkou celého textu (viz Celý text a jednotky smluv).
- Vzorce v MathML se převedou na prostý text bez struktury.
- Paragraf vnořený v článku zůstává součástí textu článku. Ve stejných stromech se nevyskytuje.
- S embeddingy byl zkušebně zaindexovaný jen OZ, a to do dočasné databáze (viz Datový model). Od 8. 12. 2026 je celá Sbírka v databázi z dumpů (viz Kontejner), databáze z docx zůstala jen pro větev `legacy`.

### Celý text a jednotky smluv

Zavedeno 15. 12. 2026 (fáze 10, krok 10.9, otevřená otázka 8). Průzkum dat ukázal kromě znění bez jednotek ještě tři místa, kde chunker text ztrácel nebo ho nešlo adresovat. Uživatel rozhodl opravit je ve stejném kroku.

- **Celý text** (`UnitKind.WHOLE_TEXT`, `cely_text`, označení „celý text“). Znění bez paragrafu, článku, přílohy i preambule je jednou jednotkou se vším textem.
  - Vynechá se záhlaví aktu (`Prefix_Number`, `Prefix_Type`, `Prefix_Author`, `Prefix_Date`, `Prefix_Title`), podpisy (`Postfix`, `Postfix_Head`) a poznámky pod čarou. Poznámky se připojí jako u jiných jednotek.
  - ID je znění a uzel dokumentu (`…/0000-00-00/dokument`).
  - Dlouhá jednotka se dělí na části jako jiné jednotky, podle odstavců a řádků.
  - Staré předpisy mají text i v části `prefix`: oznámení ze 70. let začínají „oznamuje, že…“ a vyhláška 228/1928 má v ní citovaný text. Proto se `prefix` nevynechává celý.
  - Znění, které má jen uvozovací větu (`Prefix`, např. „Národní shromáždění … usneslo se na tomto zákoně:“) nebo jen označení částí, celý text nemá a krok `chunk` ho dál přeskočí.
- **Preambule končí před vnořenými články.** e-Sbírka vnořuje články smlouvy i s oddíly pod poslední fragment preambule. Chunker pak dával celou smlouvu jako jednu jednotku „Preambule“ a „čl. 5“ nešel najít (647 z 688 znění, jejichž chunky byly jen preambule). Preambule teď končí před prvním článkem nebo prvkem členění, který je v ní vnořený.
- **Rozvolněná příloha** (`Block_Priloha_Rozvolnena`, záhlaví i text leží pod `Hlavicka_priloha`) je příloha jako `Block_Priloha`. Dřív se nechunkovala vůbec: 142 znění přišlo o 4,5 mil. znaků, hlavně sdělení ke smlouvám od roku 2023 (např. smlouvy o zamezení dvojímu zdanění).
- **Článek smlouvy `ClanekMS`** („ČLÁNEK 1“, 29 dokumentů) je článek jako `Clanek`.
- **Číslo přílohy bez záhlaví** je její pořadí mezi přílohami znění, jak to čte holé „příloha“. Dřív to byl počet všech jednotek před ní, takže příloha za čtyřmi články měla číslo 4. Číslo, které nese záhlaví jiné přílohy téhož znění, přeskočí na první volné; jinak by dotaz „příloha č. 1“ vrátil dvě přílohy (u 78 znění, většinou sdělení ke smlouvám, kde překlad bez záhlaví předchází „Příloze č. 1“). U 806 znění se tím přílohy přečíslují; žádné znění pak nemá dvě přílohy s týmž číslem (dřív 48 kolizí).

**Změřeno 15. 12. 2026** nad `fragments.sqlite` databáze celé Sbírky (rozsah k 13. 12. 2026, historie od 2020). Krok `chunk` trvá 2 min a potřebuje 330 MB.

| | Dosud | Krok 10.9 |
|---|---|---|
| Soubory chunků | 12 028 | 13 144 (+1 116) |
| Chunky | 582 714 | 602 691 (+19 977) |
| Přeskočená znění | 1 129 | 13 |
| Změněné soubory chunků | | 1 923 |
| Texty bez vektoru | | 25 739 |

- **Přeskočená znění:**
  - tři staré zákony s textem jen v uvozovací větě (280/1949, 70/1950, 93/1950);
  - pět sdělení z roku 1997, jejichž obsah e-Sbírka uložila do názvu (`Prefix_Title`);
  - pět zákonů vyhlášených v prosinci 2026, které mají zatím jen záhlaví (220–223/2026, 240/2026).
- **Nové jednotky** v nových souborech a změněných chunkech:
  - 32 842 článků;
  - 10 609 příloh, včetně přečíslovaných;
  - 3 260 paragrafů (vnořených v preambuli, např. 51/1937);
  - 2 474 chunků celého textu;
  - 1 451 zkrácených preambulí.
- **Vektory:** 25,7 tis. textů nemá vektor. Na GPU je to asi 27 min (16 textů/s jako při prvotním naplnění), na CPU řádově hodiny. Proto je lepší spustit aktualizaci po sloučení na GPU (`docker compose --profile gpu run --rm index-gpu`).
- **Ověřeno na malé databázi** (bge-m3 na GPU, obraz `cuda` s kódem větve). Databáze obsahovala čtyři znění: 10/2000 Sb. m. s., 23/1926 Sb., 147/1924 Sb. a 483/2024 Sb.
  - `get_provision` vrátí „celý text“ sdělení o výpovědi ujednání s Kubou.
  - `get_provision` vrátí čl. 1 úmluvy z roku 1926 i její krátkou preambuli.
  - `get_provision` vrátí čl. 2 smlouvy se Srí Lankou (dosud neexistoval).
  - `search_law` najde sdělení i článek smlouvy na prvním místě.
- **Zbývá:** ve zněních s jednotkami leží i tak část textu mimo všechny chunky. Rozbor je v oddílu Text mimo jednotky.

### Text mimo jednotky

Změřeno 17. 12. 2026 nad `fragments.sqlite` databáze celé Sbírky (rozsah k 13. 12. 2026, historie od 2020) s chunkerem po kroku 10.9. Fragment se počítá jako pokrytý, když:
- je členem jednotky (text, nadpis, záhlaví přílohy);
- je prvkem členění v breadcrumb chunku nebo jeho nadpisem;
- je skupinovým nadpisem jednotky;
- je poznámkou pod čarou, na kterou jednotka odkazuje.

Odhad 10 % z kroku 10.9 počítal nadpisy prvků členění jako text mimo chunky.

| | Znaky | Podíl |
|---|---|---|
| Text znění s jednotkami (13 144 znění bez 1 108 znění celého textu) | 989,7 mil. | |
| Mimo jednotky | 71,4 mil. | 7,2 % |
| z toho vydání ADR, RID a ADN (přeprava nebezpečných věcí, 33 aktů) | 49,0 mil. | 5,0 % |
| z toho ostatní akty, všechna znění | 22,4 mil. | 2,3 % |
| z toho ostatní akty, jen nejnovější znění aktu | 16,9 mil. | |

Skupiny textu mimo jednotky, u ostatních aktů v nejnovějších zněních:

- **Text smluv bez článků v příloze sdělení** (`Block_Priloha_Norma` bez jednotky, 3,3 mil. znaků, 72 aktů) a **části přílohy bez jednotek** (2,3 mil.):
  - Chunker bere `Block_Priloha_Norma` jen jako prvek členění. Ze smlouvy tak indexuje jen články a paragrafy.
  - Text členěný na části, kapitoly a číslované body nemá v chunku nic, například řády COTIF (9/2002 Sb. m. s., 19/2007 Sb. m. s.).
  - Stejná příčina platí pro vydání ADR, RID a ADN. Tam má smlouva sice úvodní články, ale přílohy A a B (asi 3 mil. znaků v každém vydání) jsou členěné na `Cast` → `Kapitola` → `Bod_Dd` („1.1.3 Vynětí z platnosti“ s vnořenými body „1.1.3.1“…).
  - Body pod kapitolou mají v ADR 2019 medián 741 znaků, 72 z 422 bodů je delších než 8 000 znaků a nejdelší, seznam nebezpečných věcí (bod v kapitole 3.2), má 818 tis. znaků.
- **Text vedle článků v příloze sdělení** (`Block_Priloha_Norma` s jednotkami, 5,2 mil. znaků ve 2 403 aktech):
  - Z toho 2,8 mil. připadá na smlouvu o přistoupení ČR k EU (44/2004 Sb. m. s.), jejíž akt o přistoupení má přílohy a protokoly bez článků.
  - Zbytek jsou „(Překlad.)“, nadpisy smluv, závěrečné protokoly, prohlášení a seznamy.
- **Úvodní text sdělení** (odstavce v `norma` mimo jednotky, 1,7 mil. znaků ve 3 069 aktech): „Ministerstvo zahraničních věcí sděluje, že dne … byla podepsána…“. Uvádí den podpisu a vstupu smlouvy v platnost a výhrady. Tento údaj server dosud nikde neukazuje.
- **Text vedle článků v příloze** (`Block_Priloha` s články, 1,0 mil. znaků v 539 aktech): příloha s články je jen obal, takže text mimo články se ztratí (např. 60/2019 Sb. m. s.).
- **Poznámky pod čarou, na které nic neodkazuje** (1,0 mil. znaků v 1 412 aktech): u 634/2004 Sb. a 586/1992 Sb. na ně neodkazuje žádný fragment znění. Jejich odkazující text byl zrušen a poznámka zůstala, takže je správné je vynechat.
- **Záhlaví aktu, uvozovací věta a podpisy** (1,8 mil. znaků): vynechávají se záměrně, název aktu nesou metadata.

Návrh řešení a otázka k rozhodnutí je otevřená otázka 12. Uživatel rozhodl indexovat jen číslované body (viz Body kapitol); úvodní text sdělení a zbytek textu v přílohách zůstávají mimo jednotky.

### Body kapitol

Zavedeno 18. 12. 2026 (fáze 10, krok 10.10, otevřená otázka 12).

- **Bod kapitoly** (`UnitKind.POINT`, `bod`, označení „bod 1.1.3“):
  - Jednotkou je `Bod_Dd` přímo pod `Kapitola`, jehož text začíná číslem s tečkami („1.1.3 Vynětí z platnosti“). Zbytek textu za číslem je nadpis jednotky a vnořené body („1.1.3.6“) jsou její text.
  - Bod „1.“ bez teček jednotkou není. Takové body mají staré smlouvy členěné na kapitoly.
  - `get_provision` na vnořený bod („bod 1.1.3.6“) vrátí bod, ve kterém leží (`unit_label.enclosing_point`). ADR se tak dá citovat, jak je zvykem.
  - Bod, který už leží v jiné jednotce (v příloze bez článků), zůstává jejím textem.
- **Kapitola je prvek členění.** Pojmenuje bod v breadcrumb a v osnově. Dřív chyběla i u 9 121 článků a paragrafů ve 197 aktech, které pod kapitolou leží.
- **Preambule končí jen před prvkem členění, který obsahuje jednotku.** Kapitola s nečíslovanými body vnořená v preambuli (250/1924 Sb., 8/1958 Sb.) tak zůstává textem preambule.
- **Smlouva v příloze sdělení bez vlastního nadpisu** se jmenuje záhlavím přílohy pod sebou a nadpisy pod ním („PŘÍLOHA A VŠEOBECNÁ USTANOVENÍ…“), což se týká 194 bloků.
- **Prvek členění bez názvu** (výměny nót a dopisy v příloze) breadcrumb vynechá. Dřív začínal breadcrumb 4 653 chunků prázdným prvkem („ > ČÁST 1“).

**Změřeno 18. 12. 2026** nad stejným `fragments.sqlite`, srovnáno se stavem po kroku 10.9.

| | |
|---|---|
| Body pod kapitolami (36 aktů, žádná shodná cesta) | 7 803 |
| Chunky bodů (7 819 z nich jsou části rozdělených bodů) | 12 250 |
| Text v chunkách navíc (31 znění, hlavně vydání ADR, RID a ADN) | 53,4 mil. znaků |
| Změněné soubory chunků | 321 |
| Texty bez vektoru | 23 182 (asi 24 min na GPU) |
| Přeskočená znění | 13 (beze změny) |

- **Ubylo:**
  - Označení kapitol, která byla textem jednotky a teď nese breadcrumb (nejvýš 340 znaků v souboru).
  - Celý text dvou souhrnných seznamů změn ADR (sm/2003/65, sm/2005/34; 311 tis. znaků). Mají body, takže už nejsou zněními bez jednotek. Mimo body zůstal úvod sdělení a tabulky mimo kapitoly.
- **Ověřeno na malé databázi** (bge-m3 na GPU, obraz `cuda` s kódem větve): ADR 2019 (23/2019 Sb. m. s.) a 250/1924 Sb.
  - `get_provision` vrátí „bod 1.1.3.6“ jako bod 1.1.3 s breadcrumb „PŘÍLOHA A … > ČÁST 1 … > KAPITOLA 1.1 …“.
  - `act_structure` ukáže přílohu, části a kapitoly s rozsahy bodů.
  - `search_law` najde bod 1.1.3 na dotaz na vynětí pro malá množství a bod 1.8.3 na dotaz na bezpečnostního poradce, oba na prvním místě.
  - Preambule 250/1924 Sb. nese i kapitolu s body.
- **Zůstává:** všechna vydání přepravních řádů jsou samostatné akty bez konce účinnosti, takže hledání vrací i starší vydání.

## Datový model

Zavedeno 30. 11. 2026 (fáze 2).

**Identita.** Identifikátory přiděluje modul zdroje, jinde jsou to neprůhledné řetězce. U e-Sbírky jsou to IRI bez společného začátku `…/esel-esb/eli/`:

| Identifikátor | Příklad |
|---|---|
| `act_id` | `cz/sb/2012/89` |
| `version_id` | `cz/sb/2012/89/2026-01-01`, vyhlášené znění `cz/sm/2000/1/0000-00-00` |
| `id` chunku | `cz/sb/2012/89/2026-01-01/dokument/norma/cast_1/hlava_2/dil_2/oddil_1/par_30`, část jednotky `…/par_5#2` |

`id` chunku je znění a cesta uzlu, kterým jednotka začíná. Přirozený klíč (druh jednotky a číslo) v celé Sbírce jednoznačný není (články uvnitř příloh, více preambulí), cesta uzlu ve znění ano. Když dvě jednotky cestu sdílí, chunker akt odmítne (`DuplicateChunkIdError`). `--prefix` zanikl. Každé znění má vlastní řádky, takže stejný paragraf ze dvou znění je v indexu dvakrát.

**Soubor chunků, formát 2** (`src/chunk_file.py`): `{"format_version": 2, "act": {…}, "version": {…}, "chunks": […]}`. Akt a znění popisují `Act` a `ActVersion` z `src/law_model.py`, znění nese i den stažení (`retrieved_on`). Holý seznam chunků (výstup dřívějších `chunker_html.py` a `chunker.py`) indexer odmítne se srozumitelnou chybou. `tools/compare_chunks.py` čte oba tvary.

**Úložiště.** V adresáři databáze je tabulka LanceDB `law_chunks` a soubor `metadata.sqlite`:

- `metadata.sqlite` (`src/metadata_store.py`) má tabulky `manifest` (jeden řádek: verze schématu a profil embedding modelu, viz Embedding), `act` a `version`. Datum dat se neukládá, je to nejstarší `retrieved_on` mezi zněními, zvlášť pro každý zdroj (`data_dates()`). Sloupce `source_system` a `source_key` a nepovinné `collection`, `year` a `number` počítají s EUR-Lex (`eu/…`, klíčem je CELEX); test úložiště takový akt ukládá.
- `law_chunks` má od schématu 2 vedle dosavadních sloupců `act_id`, `version_id`, `act_citation`, `unit`, `label`, `part`, `part_count`, `ordinal` (pořadí v dokumentu), `group_heading`, `footnotes`, `eli`, `valid_from`, `valid_to` a `content_hash`. Schéma 3 sloupce nemění, tabulka jen přestala nést embedding funkci LanceDB.

**Pravidla indexeru.**

- Vstupy se načtou dřív, než se cokoli smaže. `--recreate` se špatným vstupem databázi nezničí.
- Nová databáze a `--recreate`: smazat tabulku, založit metadata s manifestem, vytvořit tabulku. Existující tabulka má proto vždy manifest.
- Přidávání do databáze bez manifestu (schéma 1), s manifestem jiného schématu nebo s jiným profilem modelu (backend, model, jeho verze, dimenze, kontext, prefixy) indexer odmítne a poradí `--recreate`.
- Od fáze 10 (krok 10.2) přibývají tabulky a sloupce `metadata.sqlite` revizemi metadat, ne novým schématem. Revize je počet provedených kroků migrace (`metadata_migrations.MIGRATIONS`) a SQLite ji drží v `PRAGMA user_version`; databáze z doby před revizemi je v revizi 0. Indexer existující databázi na začátku běhu doplní na revizi, kterou zná, bez zásahu do tabulky chunků; metadata novější revize (zapsaná novějším kódem) odmítne. Server nad starší revizí odpoví u údajů, které ještě nemá, radou spustit `law_update.py`; ostatní nástroje odpovídají dál.
- Akt a znění se zapisují před chunky a jen když chybí. Nedokončený běh opraví opakované spuštění.
- Přeskakování je vázané na akt: `--skip AKT:JEDNOTKA:ČÍSLO`, výchozí `cz/sb/2012/89:paragraf:3080`. Platí pro všechna znění aktu a všechny části jednotky, holé `--skip` ho vypne.

**Ověřeno 30. 11. 2026 s Ollamou** (`nomic-embed-text`, RTX 4070) na dočasné databázi:

- OZ: 3 105 řádků (3 112 chunků bez sedmi částí § 3080) za 13 sekund, manifest `2 / nomic-embed-text / 768`, jeden akt, jedno znění.
- Druhý běh nepřidal nic. Běh s `--model nomic-embed-text:latest` skončil odmítnutím a databázi nezměnil. Soubor ve starém formátu skončil chybou.
- `search_law`, `get_paragraph` a `list_sources` nad novou databází fungují bez změny serveru.

**Omezení a co z fáze 2 plyne:**

- **Obsah indexu.** Po `--recreate` jsou v indexu jen akty z e-Sbírky. Stávající `law_db` se serverem funguje dál, indexer do něj ale bez `--recreate` nic nepřidá.
- **Opravy dat se do indexu nepropisují jako údaj.** Chunk je v indexu opravený, pole `corrections` s ID uplatněných oprav ale zůstává jen v souboru chunků.
- **Databáze ve schématu 2** (jen zkušební, s manifestem bez profilu modelu) se od fáze 3 musí postavit znovu.
- **Výpis serveru** odpovídá jednotkám e-Sbírky od fáze 6 (viz Server).
- **Platnost znění a zastaralý obsah** řeší od fáze 5 aktualizace (viz Aktualizace): znění ze vstupu se přepíše, platnost znění mimo vstup dodá katalog.
- **Jedinečnost cesty uzlu** je ověřená na všech 7 353 zněních v rozsahu, ze kterých vznikly chunky (2. 12. 2026, viz Složení znění z dumpů).
- **`--recreate` maže před úspěchem.** Selhaný embedding nechá prázdný index, oprava je opakované spuštění.

## Embedding

Zavedeno 1. 12. 2026 (fáze 3, první část). Indexer ani server už neznají Ollamu, jen abstrakci.

- **`src/embedding.py`:** `TextEncoder.encode(texts)` je běhové prostředí modelu. Vrací vektory a pozice textů, které model zkrátil na svůj kontext. `PrefixingEmbedder` nad ním přidává prefix dotazu a dokumentu. Indexer závisí na `DocumentEmbedder`, server na `QueryEmbedder`.
- **`EmbeddingProfile`** popisuje, čím vektory vznikly: backend, model, jeho přesná verze, dimenze, kontext v tokenech a oba prefixy. Celý profil je v manifestu (schéma 3).
- **`src/embedding_ollama.py`:** `OllamaEncoder`. Verzí modelu je digest z Ollamy, jménem to, pod kterým ho Ollama vede (`nomic-embed-text:latest`), takže `nomic-embed-text` a `nomic-embed-text:latest` jsou týž profil.
- **`src/embedding_backends.py`** je jediné místo, které zná seznam backendů (`BACKENDS`). `connect` připojí model zadaný backendem, jménem a případně revizí (`ModelChoice`) a sestaví profil, `reopen` vrátí embedder modelu z uloženého profilu: backend v procesu načte verzi z profilu, Ollama nabídne jen tu, kterou má. Když se nabídnutá verze od profilu liší, `reopen` model odmítne.
- **Zkrácení se hlásí přesně.** Ollama tokenizovat neumí, na text nad kontext ale odpoví chybou, když se jí zkracování zakáže. Encoder proto pošle dávku bez zkracování a při chybě ji projde po textech. Indexer vypíše `id` zkrácených chunků; pevný limit `MAX_EMBED_CHARS` zanikl.
- **Výchozí model indexeru** je od 2. 12. 2026 `BAAI/bge-m3` přes sentence-transformers. Model, který má záznam v `MEASURED_REVISIONS`, se bez `--revision` načte v revizi, ve které byl změřen (`bge-m3` v `5617a9f6…`), aby index odpovídal měření i poté, co hub nabídne novější commit. Jiný model se načte v nejnovější revizi.
- **Server** staví embedder pro dotazy z manifestu, až při prvním hledání. Databázi bez manifestu od fáze 6 nečte a `OLLAMA_MODEL` zanikl. Nástroje, které nehledají, model nepotřebují.
- **Indexer** dostává připojený model (`--backend`, `--model`, `--ollama-host`, `--device`). Nedostupná Ollama nebo neznámý model skončí chybou na příkazové řádce.
- **`src/embedding_sentence_transformers.py`** (zavedeno 1. 12. 2026, třetí část fáze 3): model v procesu. Knihovna je volitelná závislost (`uv sync --extra sentence-transformers`, přináší torch) a importuje se až při použití backendu, takže CI ani testy ji nepotřebují.
  - Jménem modelu je repozitář na Hugging Face (`BAAI/bge-m3`), verzí commit. Backend ho před načtením určí přes `huggingface_hub.resolve_revision` (bez sítě z cache, i z té, kterou nastavuje `SENTENCE_TRANSFORMERS_HOME`) a knihovně předá právě ten commit, takže načtený model a revize v profilu se nemohou rozejít (od 2. 12. 2026; dřív se revize četla z adresáře se snímkem `config.json` ve výchozí cache hubu).
  - Chyby načítání (neznámý repozitář, neznámé zařízení, CUDA chybějící v torch) se hlásí jako `EmbeddingBackendError`, takže indexer i měření skončí zprávou a stavem 1.
  - Model dostává prázdný prompt. Některé modely mají v konfiguraci výchozí prompt a knihovna by ho přidala sama; o tom, co model dostane, má rozhodovat jen profil.
  - Zkrácené texty se zjišťují tokenizací bez zkracování, protože model zkracuje mlčky.
- **`src/embedding_onnx.py`** (zavedeno 1. 12. 2026): model v procesu bez torch, nad ONNX Runtime a knihovnou tokenizers (`uv sync --extra onnx`). Běží jen na CPU.
  - Z repozitáře modelu na Hugging Face bere `onnx/*` a `sentence_bert_config.json`. Kontext čte z `sentence_bert_config.json`, výplňový token z `onnx/special_tokens_map.json`, revizí je adresář snímku v cache hubu. Stahuje se snímek revize, o kterou se žádá (`snapshot_download`), takže `reopen` načte commit z profilu stejně jako u sentence-transformers.
  - Od grafu chce výstup `sentence_embedding`, pooling tedy zůstává v exportovaném modelu. Graf bez něj backend odmítne. Odmítne i graf, jehož vstupy nejsou právě `input_ids` a `attention_mask` (například export, který chce i `token_type_ids`): ONNX Runtime 1.32.0 nepřijme chybějící vstup ani vstup, který graf nezná.
  - Tokenizér zkracuje na kontext modelu a ohlásí, co uřízl; dávku doplňuje encoder sám. Tokenizér nastavuje `load`; konstruktor `OnnxEncoder` předaný tokenizér nemění.
  - Konfigurace, které chybí `max_seq_length` nebo `pad_token`, jejíž kontext není celé číslo, nebo která není JSON, se hlásí jako chyba backendu se jménem souboru a údaje.
- **Dávkování podle délky** (`src/embedding_batching.py`): oba backendy v procesu dělí texty od nejdelších do dávek o nejvýš 32 textech a nejvýš 4 096² buňkách matice pozornosti (počet textů × délka nejdelšího na druhou). Paměť na pozornost roste s druhou mocninou délky, takže pevná dávka, která krátkým textům svědčí, u dlouhých vyčerpá paměť. Smyčku přes dávky a složení vektorů do pořadí vstupu mají oba encodery společnou (`embed_in_batches`).
- **Chyby modelu v procesu:** selhání torch i ONNX Runtime při embeddingu (i nedostatek paměti) se hlásí jako chyba backendu, ne tracebackem. Stejně se hlásí chyby načítání backendu ONNX: neznámý repozitář, jméno, které hub nepřečte, adresář, graf, který ONNX Runtime nepřečte, a nečitelný soubor tokenizéru. Výjimky ONNX Runtime 1.32.0 dědí přímo z `Exception` a knihovna tokenizers hlásí holou `Exception`, proto backend chytá `Exception`, vždy jen kolem jednoho volání knihovny.

Ověřeno 1. 12. 2026 s Ollamou 0.33.2 na dočasné databázi: OZ (3 105 řádků) za 12,5 s, manifest `3 / ollama / nomic-embed-text:latest / 0a109f42… / 768 / 2048`, bez zkrácení. S `--skip` (včetně § 3080) indexer vypsal šest zkrácených částí § 3080. Druhý běh s `--model nomic-embed-text:latest` nic nepřidal, běh s `bge-m3` skončil odmítnutím. Server nad novou databází použil model z manifestu bez ohledu na `OLLAMA_MODEL`, nad starou `law_db` hledá jako dřív.

Omezení:

- **Prefixy nastavuje jen měření.** `connect` je umí převzít (`Prefixes`) a zapíše je do profilu, indexer je ale zatím nepředává, takže ostrá databáze vzniká bez nich. Zvolený `bge-m3` prefixy nepoužívá, pro výchozí model to tedy sedí. Model, který je čeká (`nomic-embed-text` má dostávat `search_query: ` a `search_document: `, Ollama je sama nepřidává), by indexer zaindexoval bez nich.
- **Chyba kvůli kontextu se pozná jen podle textu zprávy** (`exceeds the context length`), Ollama pro ni nemá vlastní kód.
- **Model v procesu se načte v revizi z profilu.** `reopen` předá backendu revizi z manifestu; sentence-transformers i ONNX načtou právě ten commit, i když hub mezitím nabízí novější. Ollama starší verzi modelu nabídnout neumí, u ní `reopen` dál jen ověří digest.
- **Model v procesu musí být zadaný jménem repozitáře.** U adresáře s modelem nejde zjistit revize a oba backendy v procesu ho odmítnou dřív, než ho načtou (`embedding_hub.refuse_directory`; backend ONNX od 2. 12. 2026, do té doby končil nepřeloženou chybou hubu). Model zapečený do image tedy musí ležet v cache hubu.
- **Modely s vlastním kódem** (`trust_remote_code`, například `nomic-ai/nomic-embed-text-v1.5`) backend nenačte, protože by spouštěl kód stažený z hubu. `nomic-embed-text` se proto měří jen přes Ollamu.
- **Zařízení modelu v procesu** určuje u serveru proměnná `LAW_DEVICE`, u indexeru a měření `--device`. Bez nich ho volí knihovna. Backend ONNX běží jen na CPU.
- **Vstupní soubory se čtou až po připojení modelu.** Chybný soubor se při nedostupné Ollamě ohlásí až po ní.

## Vyhodnocení modelů

Zavedeno 1. 12. 2026 (fáze 3, druhá část). Podrobnosti a příkazy jsou v `evaluation/README.md`.

- **Korpus `evaluation/corpus/v1/`:** jedenáct předpisů ve znění účinném 1. 12. 2026, `--max-chars 8000`, 4 731 chunků. Vyhodnocuje se 4 724 chunků ve 4 671 jednotkách (bez § 3080 OZ). Popis je v `corpus.toml`, korpus se nemění.
- **Korpusy `v2` až `v4`** (2. 12. 2026) nesou tytéž předpisy, znění a jednotky dělené s limitem 4 000, 2 000 a 1 000 znaků. Slouží jen volbě limitu; modely se porovnávají nad v1.
- **Dotazy `evaluation/queries/v1.toml`:** 120 dotazů, 15 v každé z osmi kategorií. Správné jednotky jsou `AKT:JEDNOTKA:ČÍSLO`; test hlídá, že je korpus obsahuje.
- **`tools/evaluate_embedding.py`** připojí model přes `embedding_backends`, embeduje korpus a dotazy, hledá přesným kosinem v paměti (numpy) a zapíše záznam do `evaluation/results/<model>/`. Existující záznam nepřepíše.
- **Záznam** nese vše z požadavků na výběr modelu a u každého dotazu prvních 20 jednotek s podobností. Verzi běhového prostředí dodává `embedding_backends.runtime_version`; do profilu modelu nepatří, protože databázi neurčuje.
- **Způsob hledání** je v záznamu od prvního uloženého měření (`search`: vektorové, kosinus, přesné), aby se pozdější měření fulltextu a hybridního hledání nedala zaměnit s vektorovým. Od 7. 12. 2026 měří nástroj s `--search` i způsoby hledání serveru a záznam nese i analýzu textu a ANN index (viz Způsoby hledání).
- **Ověřeno 1. 12. 2026 s Ollamou 0.33.2:** nástroj doběhl s `nomic-embed-text` (s prefixy i bez nich) a s `bge-m3`, korpus embeduje za 30 až 60 s a sada modely zřetelně rozlišuje. Uložená měření jsou níže ve Výsledcích měření.

Zjištěno při ověření:

- **Zkrácení na kontext:** `nomic-embed-text` (2 048 tokenů) zkrátil 76 chunků, `bge-m3` v Ollamě 44. Jde o tabulky v přílohách, kde číslice a oddělovače dávají mnohem víc tokenů na znak než běžný text. Tokenizérem `bge-m3` má chunk korpusu průměrně 232 tokenů, 261 chunků má přes 512, 107 přes 1 024, 44 přes 2 048 a nejdelší 4 014. Limit `--max-chars 8000` tedy stačí modelu s kontextem 8 192 tokenů a nestačí modelům s kontextem 2 048.
- **Ollama model nespouští s jeho plným kontextem.** `bge-m3` umí 8 192 tokenů a `qwen3-embedding` 32 768, Ollama je ale bez volby `num_ctx` spustí se svým výchozím kontextem, tedy se 4 096, a delší text mlčky zkrátí. Měření `bge-m3:latest` a `qwen3-embedding:0.6b` z 1. 12. 2026 proto běžela se 4 096 tokeny a záznamy to uvádějí. Od 2. 12. 2026 posílá encoder v každém požadavku `num_ctx` s kontextem z popisu modelu (`show()`), takže Ollama model spustí s plným kontextem a profil je stálý údaj o modelu, nezávislý na nastavení Ollamy. U `qwen3-embedding:0.6b` to delší texty opravdu zpřístupní, u `bge-m3` ne (viz další bod). Databáze postavená dřív s kontextem z popisu modelu zůstává kompatibilní.
- **`bge-m3` v Ollamě přijme nejvýš 2 048 tokenů, ať Ollama hlásí cokoli.** Kontext v profilu a v záznamu měření je u něj jen horní mez. Příčina není dohledaná. Seznam zkrácených chunků je přesto přesný, protože vzniká z odmítnutí jednotlivých textů.
  - Změřeno 1. 12. 2026 půlením délky textu, bez `num_ctx`: Ollama 0.33.2 hlásila 4 096 a odmítla text nad 2 048 tokenů. U `nomic-embed-text` (2 046 z 2 048), `qwen3-embedding:0.6b` (4 092 z 4 096) a `embeddinggemma` (2 046 z 2 048) hlášený kontext seděl.
  - Změřeno 2. 12. 2026 stejně, s `num_ctx` z encoderu: Ollama hlásí, že `bge-m3` běží s 8 192, a nejdelší přijatý text má 2 047 tokenů. Ze 60 nejdelších chunků korpusu jich encoder zkrátil 37. `qwen3-embedding:0.6b` s `num_ctx` 32 768 přijal text o 26 859 tokenech.

### Výsledky měření

První kolo (výběr modelu), 1. 12. 2026, na RTX 4070 12 GB a Ryzenu 9 7950X3D. Korpus v1, dotazy v1, přesné vektorové hledání. Záznamy jsou v `evaluation/results/`. Běh „Ollama“ je Ollama 0.33.2, „ST“ je sentence-transformers 6.3.0 s torch 2.15.0 na GPU. Model, kterému dokumentace předepisuje prefixy, je změřený s nimi i bez nich. Sloupec Kontext je údaj z profilu; u `bge-m3` v Ollamě je skutečný limit 2 048 tokenů (viz Zjištěno při ověření).

| Model | Běh | Prefixy | Dimenze | Kontext | Zkráceno | nDCG@10 | R@1 | R@5 | R@10 | R@20 | MRR@10 | Chunků/s | Dotaz |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `BAAI/bge-m3` | ST | bez | 1024 | 8192 | 0 | 0,756 | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | 58 | 9 ms |
| `bge-m3:latest` | Ollama | bez | 1024 | 4096 | 44 | 0,755 | 0,575 | 0,850 | 0,904 | 0,950 | 0,713 | 89 | 58 ms |
| `intfloat/multilingual-e5-large` | ST | dotaz i dokument | 1024 | 512 | 262 | 0,602 | 0,429 | 0,683 | 0,775 | 0,854 | 0,549 | 89 | 9 ms |
| `embeddinggemma:latest` | Ollama | dotaz i dokument | 768 | 2048 | 63 | 0,571 | 0,379 | 0,675 | 0,738 | 0,821 | 0,519 | 98 | 50 ms |
| `intfloat/multilingual-e5-large` | ST | bez | 1024 | 512 | 261 | 0,569 | 0,412 | 0,646 | 0,717 | 0,800 | 0,524 | 90 | 9 ms |
| `Qwen/Qwen3-Embedding-0.6B` | ST | dotaz | 1024 | 32768 | 0 | 0,569 | 0,417 | 0,646 | 0,713 | 0,783 | 0,532 | 48 | 18 ms |
| `qwen3-embedding:0.6b` | Ollama | dotaz | 1024 | 4096 | 28 | 0,559 | 0,404 | 0,650 | 0,704 | 0,775 | 0,522 | 44 | 41 ms |
| `Qwen/Qwen3-Embedding-0.6B` | ST | bez | 1024 | 32768 | 0 | 0,514 | 0,375 | 0,546 | 0,650 | 0,725 | 0,476 | 48 | 19 ms |
| `qwen3-embedding:0.6b` | Ollama | bez | 1024 | 4096 | 28 | 0,511 | 0,375 | 0,546 | 0,637 | 0,725 | 0,475 | 43 | 40 ms |
| `intfloat/multilingual-e5-small` | ST | dotaz i dokument | 384 | 512 | 262 | 0,475 | 0,350 | 0,537 | 0,596 | 0,713 | 0,437 | 658 | 5 ms |
| `embeddinggemma:latest` | Ollama | bez | 768 | 2048 | 63 | 0,464 | 0,338 | 0,521 | 0,608 | 0,700 | 0,427 | 83 | 51 ms |
| `intfloat/multilingual-e5-small` | ST | bez | 384 | 512 | 261 | 0,423 | 0,283 | 0,479 | 0,571 | 0,642 | 0,379 | 661 | 5 ms |
| `nomic-embed-text:latest` | Ollama | dotaz i dokument | 768 | 2048 | 76 | 0,357 | 0,271 | 0,396 | 0,450 | 0,533 | 0,334 | 155 | 27 ms |
| `nomic-embed-text:latest` | Ollama | bez | 768 | 2048 | 76 | 0,256 | 0,158 | 0,267 | 0,375 | 0,442 | 0,225 | 153 | 25 ms |

nDCG@10 po kategoriích dotazů:

| Model | Běh | Prefixy | `lay` | `legal_term` | `paraphrase` | `keyword` | `no_diacritics` | `english` | `cross_act` | `article_or_attachment` |
|---|---|---|---|---|---|---|---|---|---|---|
| `BAAI/bge-m3` | ST | bez | 0,69 | 0,74 | 0,41 | 0,69 | 0,82 | 0,75 | 1,00 | 0,95 |
| `bge-m3:latest` | Ollama | bez | 0,68 | 0,74 | 0,41 | 0,69 | 0,82 | 0,75 | 1,00 | 0,95 |
| `intfloat/multilingual-e5-large` | ST | dotaz i dokument | 0,49 | 0,68 | 0,34 | 0,55 | 0,54 | 0,48 | 0,78 | 0,96 |
| `embeddinggemma:latest` | Ollama | dotaz i dokument | 0,27 | 0,68 | 0,18 | 0,56 | 0,59 | 0,55 | 0,86 | 0,87 |
| `intfloat/multilingual-e5-large` | ST | bez | 0,42 | 0,68 | 0,24 | 0,55 | 0,49 | 0,41 | 0,81 | 0,96 |
| `Qwen/Qwen3-Embedding-0.6B` | ST | dotaz | 0,16 | 0,63 | 0,18 | 0,46 | 0,70 | 0,63 | 0,84 | 0,95 |
| `qwen3-embedding:0.6b` | Ollama | dotaz | 0,16 | 0,63 | 0,18 | 0,43 | 0,69 | 0,61 | 0,82 | 0,95 |
| `Qwen/Qwen3-Embedding-0.6B` | ST | bez | 0,13 | 0,59 | 0,20 | 0,31 | 0,62 | 0,51 | 0,88 | 0,87 |
| `qwen3-embedding:0.6b` | Ollama | bez | 0,13 | 0,62 | 0,20 | 0,30 | 0,61 | 0,49 | 0,86 | 0,87 |
| `intfloat/multilingual-e5-small` | ST | dotaz i dokument | 0,29 | 0,72 | 0,05 | 0,56 | 0,49 | 0,12 | 0,72 | 0,84 |
| `embeddinggemma:latest` | Ollama | bez | 0,23 | 0,60 | 0,11 | 0,23 | 0,40 | 0,62 | 0,63 | 0,89 |
| `intfloat/multilingual-e5-small` | ST | bez | 0,29 | 0,59 | 0,05 | 0,51 | 0,37 | 0,11 | 0,67 | 0,80 |
| `nomic-embed-text:latest` | Ollama | dotaz i dokument | 0,07 | 0,57 | 0,02 | 0,46 | 0,56 | 0,00 | 0,55 | 0,63 |
| `nomic-embed-text:latest` | Ollama | bez | 0,02 | 0,46 | 0,00 | 0,28 | 0,32 | 0,00 | 0,42 | 0,55 |

Použité prefixy, podle dokumentace modelů:

| Model | Dotaz | Dokument |
|---|---|---|
| `nomic-embed-text` | `search_query: ` | `search_document: ` |
| `multilingual-e5` | `query: ` | `passage: ` |
| `qwen3-embedding` | `Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:` | žádný |
| `embeddinggemma` | `task: search result \| query: ` | `title: none \| text: ` |

Co z toho plyne:

- **`bge-m3` vede s odstupem** a je nejlepší v sedmi kategoriích z osmi. U článků a příloh je `multilingual-e5-large` o 0,01 výš, což je v mezích šumu, a `qwen3-embedding` s prefixem je na stejné hodnotě. Druhý `multilingual-e5-large` má celkové nDCG@10 o 0,15 nižší.
- **Laické dotazy a parafráze rozhodují.** `bge-m3` na nich má nDCG@10 0,69 a 0,41, ostatní modely nejvýš 0,49 a 0,34 (`multilingual-e5-large`). Na právních termínech jsou si modely blízko.
- **Běhové prostředí výsledek nemění.** `bge-m3` dává přes Ollamu 0,755 a přes sentence-transformers 0,756, `qwen3-embedding` 0,559 a 0,569, přestože ho Ollama má kvantovaný na Q8_0.
- **Zkrácení tabulek výsledek nemění.** `bge-m3` v Ollamě zkrátil 44 chunků na 2 048 tokenů, přes sentence-transformers žádný (nejdelší chunk má 4 014 tokenů), a metriky jsou stejné. Sada dotazů ovšem na dlouhé tabulky v přílohách téměř necílí.
- **Krátký kontext stojí málo.** `multilingual-e5` zkracuje na 512 tokenů 262 chunků z 4 724, tedy 5,5 %.
- **Prefixy pomáhají všem modelům, které je čekají:** o 0,03 (`multilingual-e5-large`) až 0,11 (`embeddinggemma`). Pořadí modelů nemění.
- **`nomic-embed-text` anglickému dotazu na český text nerozumí** (nDCG@10 je 0,00) a je poslední i s prefixy. Do 2. 12. 2026 byl výchozím modelem.
- **Rychlost na GPU:** `bge-m3` embeduje 58 chunků za sekundu přes sentence-transformers a 89 přes Ollamu, která ale dlouhé texty zkracuje na 2 048 tokenů. Milion chunků by tedy trval tři až pět hodin. Dotaz trvá 9 ms v procesu a 58 ms přes Ollamu.
- **Měření není úplně opakovatelné.** Dva běhy `qwen3-embedding` v Ollamě bez prefixů daly nDCG@10 0,513 a 0,511. Rozdíly pod 0,01 proto nic neznamenají.

Neměřeno přes sentence-transformers: `embeddinggemma` (repozitář na Hugging Face vyžaduje přihlášení a souhlas s podmínkami) a `nomic-embed-text` (vyžaduje spouštění kódu staženého z hubu). Oba mají měření z Ollamy.

Druhé kolo (výběr běhového prostředí) se tím zúžilo na `bge-m3`: sentence-transformers proti ONNX na CPU. Změřeno 1. 12. 2026 na Ryzenu 9 7950X3D (16 jader, 32 vláken) bez GPU, s pamětí procesu omezenou na 9 GB. Oba běhy načetly tutéž revizi modelu (`5617a9f6…`) a 32bitové váhy; ONNX Runtime 1.32.0 běžel s výchozím nastavením vláken a optimalizací grafu.

| Běh | Zařízení | nDCG@10 | R@5 | R@10 | Zkráceno | Korpus | Chunků/s | Dotaz |
|---|---|---|---|---|---|---|---|---|
| sentence-transformers | GPU | 0,756 | 0,858 | 0,904 | 0 | 82 s | 58 | 9 ms |
| sentence-transformers | CPU | 0,756 | 0,858 | 0,904 | 0 | 1 641 s | 2,9 | 125 ms |
| ONNX Runtime | CPU | 0,756 | 0,858 | 0,904 | 0 | 1 983 s | 2,4 | 112 ms |

- **Výsledek hledání je stejný.** Všech 120 dotazů má ve všech třech bězích stejných prvních 20 jednotek ve stejném pořadí a podobnosti se liší nejvýš o 0,000005. Běhové prostředí ani zařízení tedy kvalitu neurčují.
- **ONNX Runtime není na CPU rychlejší než torch.** Korpus embeduje o pětinu déle (33 minut proti 27), dotaz zodpoví o desetinu rychleji. Každý běh proběhl jednou a na počítači, kde běžely i jiné programy, takže rozdíl v dotazech je na hraně toho, co měření rozliší.
- **CPU je na indexování dvacetkrát pomalejší než GPU.** Milion chunků by trval čtyři až pět dní proti pěti hodinám. Index celé Sbírky tedy vzniká na GPU, nebo se šíří hotový; na CPU stačí embedovat dotazy a přírůstky.
- **Dotaz na CPU trvá desetinu sekundy,** což pro server stačí.
- **Paměť:** oba běhy se vešly do 9 GB. Na vzorku se třemi nejdelšími chunky (kolem 4 000 tokenů) měl proces nejvýš 4,2 GB. Bez dávkování podle délky měření na CPU neproběhlo vůbec, protože dávka dlouhých textů paměť vyčerpala.
- **ONNX se vyplatí velikostí instalace, ne rychlostí.** ONNX Runtime s knihovnou tokenizers zabírá 85 MB. Torch, jak ho přináší extra `sentence-transformers`, zabírá 5,1 GB, z toho 1,1 GB samotný torch a zbytek knihovny pro CUDA. Váhy modelu mají v obou případech 2,3 GB.

Start serveru a velikost instalace, doplněno 2. 12. 2026. Každý běh je nový proces, který načte `bge-m3` a zodpoví jeden krátký dotaz; čas se měří od startu procesu včetně importu knihoven, soubory modelu byly v paměti systému. Dva běhy, uvedený je rozsah.

| Běh | Zařízení | Načtení modelu | První dotaz | Další dotazy | Paměť procesu |
|---|---|---|---|---|---|
| ONNX Runtime | CPU | 1,6–1,9 s | 0,07–0,08 s | 39–63 ms | 1,5 GB |
| sentence-transformers | CPU | 7,9–9,5 s | 0,14–0,54 s | 70–71 ms | 2,3–2,4 GB |
| sentence-transformers | GPU | 8,3–8,6 s | 0,16–0,27 s | 7–8 ms | 3,4 GB |

- **Torch jen pro CPU** (`torch-2.15.0+cpu` pro cp314, z indexu `download.pytorch.org/whl/cpu`) má wheel o 210 MB a po rozbalení 753 MB. Údaj je z adresáře wheelu, instalovaný nebyl. Ostatní knihovny, které přináší extra `sentence-transformers` (transformers, scipy, scikit-learn, sympy, networkx, tokenizers), zabírají v instalaci 264 MB. Instalace bez GPU má tedy kolem 1 GB proti 85 MB u ONNX Runtime a 5,1 GB s knihovnami pro CUDA.
- **Další dotazy na CPU** vycházejí rychleji (39 až 71 ms) než v měření nad sadou dotazů (112 a 125 ms), protože se opakuje jeden krátký dotaz.

Neměřeno: kvantovaný model (8bitové váhy by na CPU zrychlily, dávají ale jiné vektory, takže potřebují vlastní měření kvality; oficiální repozitář `BAAI/bge-m3` je nenabízí), ladění počtu vláken ONNX Runtime a rychlost torch sestaveného jen pro CPU (měření na CPU běžela s torch z PyPI, který nese i knihovny pro CUDA).

Omezení:

- **Dotazy neprošel právník.** Sestavil je model Claude a ověřil proti textu korpusu.
- **Relevance je binární** a dotaz má jednu nebo dvě správné jednotky. Další ustanovení, která by na dotaz také odpovídala, se počítají jako chyba, takže metriky jsou spíš dolní odhad.
- **Text chunku nenese název předpisu.** Dotaz, který předpis jen jmenuje („účinnost zákona o elektronické identifikaci“), nemůže žádný model zodpovědět, a sada takové dotazy neobsahuje. Jestli název předpisu do embed textu přidat, je otázka pro fázi 6.

### Rozhodnutí o modelu

Rozhodnuto 2. 12. 2026 nad výsledky výše.

| Co | Rozhodnutí | Proč |
|---|---|---|
| Model | `BAAI/bge-m3`, revize `5617a9f61b028005a4858fdac845db406aefb181`, bez prefixů. 1 024 dimenzí, kontext 8 192 tokenů, licence MIT. | nDCG@10 0,756 proti 0,602 u druhého `multilingual-e5-large`. Vede v sedmi kategoriích z osmi, nejvíc na laických dotazech (0,69 proti 0,49) a parafrázích (0,41 proti 0,34). Žádný chunk korpusu nezkrátí. |
| Běhové prostředí | Torch přes sentence-transformers, pro indexování i pro server. | Jedno prostředí pro oboje: databázi čte totéž prostředí, které ji postavilo, a indexování na GPU nepotřebuje nic dalšího. Cenou je větší instalace (kolem 1 GB bez GPU proti 85 MB), delší start (8 až 9 s proti 2 s) a víc paměti (2,3 GB proti 1,5 GB) než u ONNX Runtime; výsledky hledání jsou stejné. |
| Záznamy | `evaluation/results/BAAI-bge-m3/20261201T201138Z__sentence-transformers__5617a9f61b02.json` (GPU) a `…20261201T220433Z__sentence-transformers__5617a9f61b02.json` (CPU). | |

Co z rozhodnutí plyne:

- **Indexer** má `bge-m3` přes sentence-transformers jako výchozí a načítá ho ve změřené revizi (viz Embedding).
- **Server** se nemění: čte model z manifestu databáze. Databázi postavenou výchozím modelem tedy čte přes torch, na zařízení z `LAW_DEVICE`.
- **Knihovny výchozího backendu zůstávají volitelnou závislostí** (`uv sync --extra sentence-transformers`), aby CI a testy nemusely instalovat torch. Jestli se stanou povinnou, se rozhodne s kontejnerem (úkol ve fázi 3).
- **ONNX Runtime** zůstává volitelným backendem. Databázi postavenou přes torch jím server číst neumí, protože backend je součástí profilu v manifestu; s rozhodnutím pro torch to není potřeba.
- **Stávající `law_db`** (z docx, `nomic-embed-text` přes Ollamu, bez manifestu) fungovala dál až do migrace. Po ní (fáze 8, 9. 12. 2026) ji obsluhuje jen větev `legacy`.

### Limit `--max-chars`

**Rozhodnuto 2. 12. 2026: limit zůstává 8 000 znaků.** Zadání znělo limit snížit a přeměřit; měření rozdíl v kvalitě nenašlo a nižší limit by jen přidal vektory.

Změřeno 2. 12. 2026 na RTX 4070 přes sentence-transformers, `bge-m3` v revizi `5617a9f6…`. Korpusy v2 až v4 mají tytéž předpisy, znění i jednotky jako v1 a liší se jen limitem. Záznamy jsou v `evaluation/results/BAAI-bge-m3/`.

| Korpus | `--max-chars` | Chunků | Chunků stejných jako ve v1 | Zkráceno | nDCG@10 | R@1 | R@5 | R@10 | R@20 | MRR@10 | Záznam |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v1 | 8 000 | 4 724 | 4 724 | 0 | 0,756 | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | `20261201T201138Z…` |
| v2 | 4 000 | 4 823 | 4 627 | 0 | 0,755 | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | `20261202T090418Z…` |
| v3 | 2 000 | 5 159 | 4 500 | 0 | 0,750 | 0,558 | 0,858 | 0,912 | 0,950 | 0,703 | `20261202T090617Z…` |
| v4 | 1 000 | 6 422 | 4 104 | 0 | 0,758 | 0,575 | 0,842 | 0,908 | 0,950 | 0,715 | `20261202T090806Z…` |

- **Limit kvalitu hledání měřitelně nemění.** nDCG@10 se pohybuje mezi 0,750 a 0,758, tedy v rozmezí, které dají i dva běhy téhož měření (viz „Měření není úplně opakovatelné“). U limitu 1 000 se sedm dotazů zlepšilo a šest zhoršilo, u 2 000 se dva zlepšily a pět zhoršilo, u 4 000 se jeden zhoršil.
- **Nižší limit znamená víc chunků:** o 2 % při 4 000, o 9 % při 2 000 a o 36 % při 1 000 znacích. Tolikrát víc vektorů by měl i index celé Sbírky.
- **Sada dotazů dlouhé jednotky zkouší málo.** Jednotku, kterou by limit rozdělil, hledá 7 dotazů ze 120 při 4 000 znacích, 18 při 2 000 a 39 při 1 000. Medián hledané jednotky je 735 znaků. Měření tedy neříká, že na limitu nezáleží, jen že rozdíl nenašlo.
- **Limit nepokrývá poznámky pod čarou.** Počítá se do něj záhlaví a text jednotky; poznámky, na které část odkazuje, se k embed textu připojují navíc. Embed text přes limit má 2 chunky při 8 000 znacích, 11 při 4 000, 35 při 2 000 a 112 při 1 000; nejdelší je § 1 NV 361/2007 s 3 148 znaky textu a 9 987 znaky embed textu.
- **Rozhodnuto 13. 12. 2026: poznámky pod čarou zůstávají mimo limit.** Měřeno na všech 180 428 chunkách celé Sbírky z dumpů z 8. 12. 2026 (a 1 224 chunkách EU) tokenizerem `bge-m3` v revizi `5617a9f6…`:
  - Embed text nad 8 000 znaků má 756 chunků Sbírky, z nich 736 s poznámkami, a 4 chunky EU (nejvýš 11 353 znaků, příloha I NIS2).
  - Do kontextu 8 192 tokenů se nevejde 7 chunků ze 4 jednotek. Poznámky za tím jsou jen u § 1 zákona 481/2012 Sb. (dvě znění, 8 530 a 8 590 tokenů: 214 znaků textu a poznámka o 30 tisících znacích). Model tam zkrátí konec poznámky, ne text ustanovení.
  - Ostatních 5 chunků jsou části příloh bez poznámek, jejichž jediný řádek je delší než limit: příloha č. 4 vyhlášky 441/2013 Sb. (25 915 tokenů), příloha č. 1 vyhlášky 292/2015 Sb. (10 892) a příloha vyhlášky 134/1998 Sb. ve třech zněních (9 359). Dělení po řádcích takový řádek nerozdělí, model ho zkrátí a indexer vypíše `id`.
  - Kdyby se poznámky počítaly do limitu, dělilo by se kvůli nim přes 700 chunků, a do kontextu by to nedostalo ani jeden: poznámka jde s celou částí, která na ni odkazuje, takže § 1 zákona 481/2012 Sb. by s poznámkou o 30 tisících znacích zůstal nad kontextem i po rozdělení.
- **Do kontextu `bge-m3` se 8 000 znaků vejde s rezervou.** Text korpusu dává průměrně 0,31 a nejvýš 0,54 tokenu na znak (tabulky), nejdelší chunk má 4 014 tokenů z 8 192. Ani text ze samé interpunkce nedá víc než token na znak.
- **Rychlost z těchto záznamů se s v1 nedá srovnávat** (44 až 66 chunků za sekundu proti 58): měření běžela jiný den a GPU sdílela s jinými programy.

## Opravy dat

Výjimky z pravidel chunkeru nejsou v kódu, ale v datech: `corrections/<akt>.toml`, tedy například `corrections/sb/2004/235.toml`. Načítá a uplatňuje je `src/esbirka_corrections.py`.

```toml
[[correction]]
id        = "dph-57-cizi-nadpis"
target    = "§ 57"
operation = "clear_group_heading"
expect    = { group_heading = "Nájem nemovité věci" }
reason    = "§ 57 (výchova a vzdělávání) nemá vlastní nadpis a přenosem dostane nadpis § 56a, který se k němu nevztahuje."
found     = 2026-11-29
```

- **Nejsou to migrace.** Chunky se pokaždé skládají znovu ze zdroje, oprava se proto uplatní při každém běhu a nikde se neeviduje, že už proběhla. Uplatňuje se na složené jednotky před dělením na části, takže `content_hash` pokrývá opravený text a detekce změn (fáze 5) opravený chunk přepočítá sama.
- **Cíl** je označení jednotky (`§ 57`, `Čl. 5`, `Příloha č. 2`) a v aktu musí být jediný.
- **Pojistka `expect`:** oprava říká, co má v datech najít. Když to nenajde (e-Sbírka chybu opravila, novela ustanovení změnila), neuplatní se. Rozsah znění se proto u opravy neuvádí.
- **Operace** jsou uzavřená sada v kódu, soubor je jen parametrizuje. Zatím existuje jediná, `clear_group_heading`. Další (nastavení nadpisu, přetypování fragmentu u chyby ve zdroji) se přidá, až ji bude potřebovat konkrétní případ.
- **Výsledek:** CLI vypíše počet uplatněných oprav a ke každé neuplatněné varování (zastaralá, bez cíle, nejednoznačný cíl). Neuplatněná oprava data nemění a běh nezastaví. Chybný soubor oprav běh ukončí dřív, než se cokoli stáhne.
- **Dohledatelnost:** chunk nese v poli `corrections` ID oprav, které se na něj uplatnily.

Ověřeno 29. 11. 2026 na živých datech: u zákona o DPH (znění 2026-01-01) a zákona 12/2020 (znění 2025-11-01) se změnil jen cílový paragraf. V OZ se neuplatňuje žádná oprava a všech 3 112 otisků obsahu zůstalo stejných.

Omezení: ruční opravy neškálují na celou Sbírku. Hodí se na známé výjimky, o kvalitě zbytku rozhoduje heuristika.

## Výsledky průzkumu dumpů

Ověřeno 2. 12. 2026 na dumpech vygenerovaných téhož dne. Tvar se zjišťoval na celých dumpech 001 a 002 a na prvních 2 MB komprimovaných dat 003 a 004 (56 tisíc, resp. 27 tisíc záznamů); skládání znění (viz níže) prošlo celé dumpy 001, 003 a 004.

### Tvar

- Každý dump je jeden objekt JSON s polem `položky`, záznamy jsou odsazené na víc řádků. Číselníky mají před polem `položky` ještě `@context`, `iri`, `typ` a `název`.
- IRI jsou zkrácená předponou `esel-esb:` (= `https://opendata.eselpoint.gov.cz/esel-esb/`). Kódy z číselníků jsou buď v poli `…-položka` (`"cis-esb-sbírka-položka": "sb"`), nebo jen v IRI (`"cis-esb-druh-právního-aktu": {"iri": "…/položka/CISTNOV"}`).
- **001 PravniAktZneni** (180 MB gz, 118 847 záznamů znění): účinnost od/do, typ znění (`KONSOL`, `VYHLZNE`), stav vyhlášení, kopie metadat aktu (podtyp, druh, datum zrušení) a **seznam IRI všech fragmentů znění** (`právní-akt-znění-fragment`). Čas poslední změny znění je v poli `znění-datum-čas-poslední-změny`, ve SPARQL vidět není. Pole `znění-vazba-akt` nese vazby na jiná znění (typy `REDAKOPR`, `ODKAZ`…).
- **002 PravniAkt** (5,5 MB gz, 46 120 aktů): citace, název, kód sbírky a seznam znění s časem poslední změny a stavem vyhlášení.
- **003 PravniAktZneniFragment** (1,2 GB gz): uzel stromu znění s IRI (cesta), předkem, citací (`§ 1`), označením uzlu (`§ 1.`), hierarchií (`/1/2/`) a odkazem na text (`právní-akt-fragment.fragment-id`). Záznamy jednoho znění jdou za sebou, znění ale nejsou seřazená podle ID.
- **004 PravniAktFragment** (534 MB gz): text fragmentu (`fragment-text`, stejný markup jako ve SPARQL) a jeho typ (`cis-esb-typ-fragmentu-položka`). Záznamy nejsou seřazené podle `fragment-id`.
- Strom fragmentů pro chunker (`Fragment`) jde tedy složit z 003 a 004 spojením přes `fragment-id`. Uzly a texty vybraných znění se proto ukládají do SQLite, ne do slovníku v paměti (viz Složení znění z dumpů).
- Uzel v 003 odkazuje na znění číslem dokumentu (`znění-dokument-id`, stejné pole má záznam v 001), ne IRI. Jedno IRI znění může mít víc dokumentů v různých stavech vyhlášení (136/2015 Sb., znění 2026-10-31: `PUBLIKOV`, `DEPUBLIK` a `STORNO`), proto se uzly přiřazují podle dokumentu.
- Citace uzlu je v poli `znění-fragment-citace` a odpovídá citaci ze SPARQL (`Příloha  Čl. 1` i s dvojitou mezerou). Pole `znění-fragment-citace-text` je jiný zápis (` Část I` místo `Část 1`) a chunker ho nepotřebuje.
- Celý dump 003 má 29 000 212 uzlů, všechny s odkazem na text. Dump 004 má 6 618 030 textů.

Zjištění důležitá pro výběr rozsahu:

- **Druh aktu** (`cis-esb-druh-právního-aktu`, číselník bez vlastní datové sady): `NOPRAKT` nový právní akt, `CISTNOV` čistá novela, `SMISNOV` smíšená novela. Čisté novely mají často i konsolidovaná znění (přechodná ustanovení, účinnost).
- **Stav vyhlášení:** kromě `PUBLIKOV` jsou v dumpu záznamy `DEPUBLIK`, `DALSINOV` a `STORNO`. Stejné IRI znění se může opakovat v různých stavech (136/2015 Sb., znění 2026-10-31, třikrát). Mezi záznamy `PUBLIKOV` duplicitní IRI nejsou.
- **Metadata aktu se opakují u každého znění zvlášť a nemusí se shodovat.** Datum zrušení má často jen konsolidované znění, vyhlášené ne (78/1996 Sb.). Naopak u 66/2022 Sb. nesou zrušení jen starší znění. Platí údaje z nejnovějšího znění.
- **Vyhlášené znění nemá konec účinnosti**, takže u zrušeného aktu by formálně „platilo“ dál. Vyhlášené znění se proto bere jen u aktů, které žádné konsolidované znění nemají (smlouvy, několik starých předpisů).
- Pole `znění-nikdy-nebyl-účinný` (171 znění) a `znění-je-zrušen` (382) výběr nepotřebuje: první se týká jen zrušených aktů, druhé označuje znění aktů zrušených k budoucímu datu.
- Uzel paragrafu, resp. článku má v IRI poslední segment `par_…`, resp. `cl_…`, hlavička přílohy `priloha_…`. Počty jednotek jde proto spočítat jen z dumpu 001, bez textů. Na kontrolních aktech sedí s chunkerem: OZ 3 106 § (budoucí znění 2027: 3 108), Ústava 114 čl., zákon o DPH 353 § + 6 příloh, ZOK 791 §, zákon 12/2020 47 §, smlouva 1/2000 8 čl.

### Licence

Záznamy datových sad 001–004 v NKOD (např. <https://data.gov.cz/zdroj/datové-sady/00007064/1296131372>) mají podmínky užití: neobsahuje autorská díla, není autorskoprávně chráněnou databází, není chráněna zvláštním právem pořizovatele databáze, neobsahuje osobní údaje. NKOD je mapuje na CC0. Data tedy smíme volně zpracovávat i šířit, včetně snímku databáze (fáze 7).

### Rozsah a počty

`src/esbirka_scope.py` vybírá znění k vektorizaci jen ze záznamů dumpu 001:

- sbírky `sb` a `sm`,
- podtypy aktů typu právní předpis (`ZAKONUST`, `ZAKON`, `OPATRSEN`, `NARIZENI`, `VYHLASKA`, `DEKRETUST`, `DEKRET`) a mezinárodní akt (`MSSMLOUVA`, `MSOZNAMENI`, `MSOPRAVA`),
- bez čistých novel, smíšené novely zůstávají (mají vlastní ustanovení),
- bez aktů zrušených k danému dni (podle nejnovějšího znění),
- jen znění ve stavu `PUBLIKOV`,
- z každého aktu znění účinné k danému dni a všechna konsolidovaná znění s účinností později.

Mimo rozsah tak zůstávají i sdělení, oznámení, nálezy Ústavního soudu, usnesení a **úplná znění** (`ZNENIUPL`, 386 aktů s 37 tisíci jednotek), která jen opakují konsolidovaný text jiného aktu.

Rozsah k 2. 12. 2026 (`uv run python src/esbirka_scope.py 001PravniAktZneni.json.gz --date 2026-12-02`, 45 s, 190 MB paměti):

| Skupina | Akty | Účinná znění | § | Čl. | Přílohy | Budoucí znění | Jednotky v budoucích |
|---|---|---|---|---|---|---|---|
| sb ZAKON | 971 | 971 | 43 833 | 343 | 670 | 198 | 29 844 |
| sm MSSMLOUVA | 1 858 | 1 858 | 57 | 31 913 | 1 648 | 0 | 0 |
| sb MSSMLOUVA | 1 568 | 1 568 | 562 | 28 763 | 1 198 | 0 | 0 |
| sb VYHLASKA | 1 934 | 1 934 | 21 034 | 859 | 4 307 | 53 | 2 019 |
| sb NARIZENI | 776 | 775 | 5 870 | 206 | 2 090 | 15 | 152 |
| ostatní (dekrety, ústavní zákony, sdělení ke smlouvám…) | 1 112 | 1 112 | 685 | 747 | 18 | 0 | 0 |
| **Celkem** | **8 219** | **8 218** | **72 041** | **62 831** | **9 931** | **266** | **32 015** |

- Účinná znění mají **144 803 jednotek** (paragrafy, články, přílohy), k tomu se přidají preambule a části rozdělených jednotek. Budoucí znění mají dalších 32 tisíc jednotek. Nezměněný text má napříč zněními stejné ID fragmentu, takže se při změnové vektorizaci (fáze 5) většina nejspíš nepřepočítá. Kolik textu se mezi účinným a budoucím zněním skutečně mění, změřené není.
- Téměř polovinu jednotek tvoří články mezinárodních smluv (60 tisíc).
- Vybraná znění mají 2 248 090 uzlů s 1 932 195 různými texty (změřeno hromadným naplněním, viz Složení znění z dumpů).
- 1 525 aktů nemá v účinném znění ani jednu jednotku (paragraf, článek, přílohu): hlavně sdělení ke smlouvám (`MSOZNAMENI`, 983) a nestrukturované smlouvy (`MSSMLOUVA`, 482), dále 50 vyhlášek, zákonů a nařízení. Jejich text je v obecných fragmentech. Chunker z části z nich složí aspoň preambuli; žádný chunk nevznikne z 1 131 znění (viz Složení znění z dumpů).

Omezení:

- Akt, který ještě není účinný a nemá konsolidované znění, se nevybere. K 2. 12. 2026 takový v rozsahu není.
- Rozsah je natvrdo v konstantách `esbirka_scope.py`. Číselník podtypů (017) se nenačítá.

### Složení znění z dumpů

Zavedeno 2. 12. 2026. `src/esbirka_load.py` naplní Sbírku ve dvou krocích:

- **`import`** vybere z dumpu 001 znění v rozsahu (`esbirka_scope.py`) a do pracovního úložiště `fragments.sqlite` (`src/esbirka_fragment_store.py`) uloží jen jejich uzly z dumpu 003 a jen texty, na které tyto uzly odkazují, z dumpu 004. Od 13. 12. 2026 uloží i odkazy jejich jednotek z dumpu 008 (viz Odkazy mezi ustanoveními). Úložiště je kopie vstupních dat mimo databázi indexu (rozhodnuto 2. 12. 2026): jde zahodit a postavit znovu, každý import ho naplní celé znovu. Dřív než cokoli smaže, ověří, že jsou všechny dumpy na místě.
- **`chunk`** složí z každého uloženého znění soubor chunků (od kroku 10.5 ve formátu 4, viz Odkazy mezi ustanoveními; `sb_2012_89_2026-01-01.json`, vyhlášené znění `sm_2000_1_0000-00-00.json`) stejnými funkcemi jako `chunker_esbirka.py`, včetně oprav dat. Indexuje se pak `indexer.py` (rozhodnuto 2. 12. 2026: výstupem jsou soubory, ne rovnou index). Znění bez textu, bez jednotek nebo se dvěma jednotkami na jedné cestě uzlu přeskočí a vypíše s důvodem na chybový výstup, takže jedno vadné znění naplnění nezastaví.
- Strom znění skládá ze surových fragmentů stejná funkce jako u SPARQL (`esbirka_fragments.fragment_tree`). Test na výřezech skutečných dumpů ověřuje, že smlouva 1/2000 dá z dumpů stejný strom i stejný soubor chunků jako z nahraných odpovědí SPARQL.

Běh nad dumpy z 2. 12. 2026 (`--date 2026-12-02`, výchozí `--max-chars 8000`):

| Krok | Výsledek | Čas | Paměť |
|---|---|---|---|
| `import` | 8 484 znění (8 218 účinných, 266 budoucích), 2 248 090 uzlů, 1 932 195 textů; `fragments.sqlite` má 1,25 GB | 4 min 38 s | 268 MB |
| `chunk` | 7 353 souborů chunků (835 MB), **180 380 chunků** (146 646 v účinných, 33 734 v budoucích zněních); 1 131 znění přeskočeno, všechna proto, že z nich nevznikla žádná jednotka; uplatněné opravy 3 z 3 | 43 s | 290 MB |

- Chunky pokrývají 103 318 paragrafů, 46 392 článků, 11 613 příloh a 2 979 preambulí. Rozdělit bylo potřeba 3 142 jednotek.
- Žádné vybrané znění není bez textu a žádné nemá dvě jednotky na jedné cestě uzlu.
- **Shoda se SPARQL:** soubory chunků z dumpů se shodují chunk po chunku (ID, text, nadpisy, poznámky, otisk, pořadí) s výstupem `chunker_esbirka.py` ze SPARQL endpointu, a to u Ústavy, zákona o DPH, OZ a smlouvy 1/2000 staženými týž den i u všech jedenácti předpisů korpusu `evaluation/corpus/v1/` (staženého 1. 12. 2026). Liší se jen den stažení v záhlaví znění.

Omezení:

- Úložiště a soubory chunků se vždy staví celé znovu. Co se od minulého běhu změnilo, pozná až indexer (viz Aktualizace).
- Soubory chunků znění, které z rozsahu vypadlo, krok `chunk` od 4. 12. 2026 z výstupního adresáře smaže (jen soubory pojmenované jako soubor chunků), takže adresář nese právě znění v rozsahu.
- Den stažení (`retrieved_on`) je den běhu kroku `chunk`, ne den vygenerování dumpů.

## Aktualizace

Zavedeno 4. 12. 2026 (fáze 5). Měsíční aktualizace je stejný postup jako prvotní naplnění, jen nad čerstvými dumpy a nad existující databází:

```bash
uv run python src/esbirka_load.py import dumps --store esbirka/fragments.sqlite
uv run python src/esbirka_load.py chunk --store esbirka/fragments.sqlite --output esbirka/chunks \
  --catalog esbirka/catalog.json
uv run python src/indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json
```

- **Obsah z celých dumpů** (rozhodnuto 4. 12. 2026). Dumpy jsou každou noc plný stav a import se složením trvá kolem pěti minut, takže změněná znění nemusí chodit přes SPARQL endpoint, který už vracel prázdná data a jehož limity neznáme. Co se změnilo, pozná indexer podle otisků, ne dump 001 podle času poslední změny.
- **Znění ze vstupu indexer srovná se souborem.** U každého znění porovná řádky v tabulce se soubory chunků: `id`, otisk obsahu a všechny krátké sloupce (pořadí, akt, jednotku, označení, část, ELI, zdroj, počet znaků, platnost; `chunk_table.RowFingerprint`). Textové sloupce pokrývá otisk obsahu, takže se řádek přepíše i tehdy, když se změní jen způsob, jak chunker nebo indexer některý sloupec odvozuje. Znění, které se liší v čemkoli, přepíše celé, takže zmizí i osiřelé chunky a novela ukončená platnost se propíše do všech řádků. Stejné znění nechá být.
- **Embedding jen pro nový text.** Vektor se počítá jen pro text, jehož otisk obsahu databáze ještě nemá; jinak se převezme uložený vektor, a to i z jiného znění nebo z textu zapsaného dřív v tomtéž běhu. Nové konsolidované znění má nové `id` všech chunků (identifikátor znění je jeho součástí), nezměněné paragrafy ale dostanou vektor z předchozího znění. Stejný text se v jednom znění embeduje jednou.
- **Historie a katalog** (rozhodnuto 4. 12. 2026: znění mimo rozsah zůstávají). Znění, které z rozsahu vypadlo, už soubor chunků nemá, a konec jeho účinnosti se proto indexer dozví z katalogu (`version_catalog.py`, `esbirka/catalog.json`): seznamu všech znění, která dump 001 vede jako vyhlášená (stav `PUBLIKOV`), s jejich účinností. Krok `import` je ukládá do `fragments.sqlite`, krok `chunk` zapíše katalog. Indexer s `--catalog` dá známým zněním mimo vstup platnost z katalogu (v metadatech i v řádcích) a znění, která katalog nevede, smaže i s aktem, kterému tím žádné znění nezůstane. Katalog posuzuje jen znění ze svého zdroje (`source_system`). Bez `--catalog` indexer znění mimo vstup nechá být.
- **Pojistka proti neúplnému katalogu.** Katalog, který nevede žádné znění nebo podle kterého by zmizelo víc než 10 známých znění a zároveň víc než 5 % z nich, indexer odmítne dřív, než v databázi cokoli změní (`ImplausibleCatalogError`, stav 1). Podíl se počítá ze známých znění mimo vstup, tedy z historie, která je zpočátku malá. Když e-Sbírka opravdu stáhne víc vyhlášení naráz, povolí je `--allow-withdrawals POČET` (hláška uvádí potřebný počet). Zdroj stahuje vyhlášení jen výjimečně, takže takový katalog je spíš oříznutý soubor nebo změna kódu stavu vyhlášení; podle něj by indexer smazal velkou část databáze. S `--recreate` se tabulka smaže dřív, než se katalog posoudí.
- **Úložiště bez vyhlášených znění.** Krok `chunk` nad `fragments.sqlite` z doby před fází 5 (bez tabulky `published_version`) skončí chybou dřív, než cokoli zapíše, a poradí spustit znovu `import`.
- **Souhrn.** Indexer vypíše nová, změněná a nezměněná znění, znění s novou platností a stažená znění, počet spočítaných a převzatých vektorů a identifikátory všech znění kromě nezměněných.
- **Zhutnění tabulky.** Každé přepsané znění přidá do LanceDB malý soubor. Na tabulce velikosti Sbírky (180 tisíc řádků) zpomalí 2 000 malých zápisů dotaz o řád (63 ms proti 4 ms), proto indexer po zápisu tabulku zhutní (`optimize`) a pak staví ANN index. Dotaz na vektory podle otisků trvá na takové tabulce 5 ms (jeden otisk) až 100 ms (500 otisků), přečtení otisků celé tabulky 0,6 s.
- **Úklid verzí tabulky** (zavedeno 8. 12. 2026). Každý zápis je nová verze LanceDB s vlastním manifestem a manifest roste s počtem fragmentů; po prvotním naplnění měla tabulka 14 763 verzí a manifesty 6,5 GB z 9,4 GB. Zhutnění by verze mazalo až po sedmi dnech, proto žádnou nemaže (`chunk_table.KEEP_EVERY_VERSION`) a indexer po běhu, který něco zapsal, a po stavbě indexů smaže verze tabulky vystřídané před víc než 30 s (`indexer.VERSION_GRACE`, `ChunkTable.remove_versions_superseded_before`). Lhůta patří dotazu serveru: ten si poslední verzi načte na začátku dotazu a dotaz, který začal před zápisem, dočítá verzi, kterou zápis vystřídal. Když její soubory zmizí, selže (ověřeno: `Not found` u datového souboru). Lhůta se proto počítá od chvíle, kdy verze přestala být poslední, ne od jejího vzniku: úklid nechá i verzi, která byla poslední před 30 s. LanceDB přijímá jen stáří verzí měřené jejími hodinami, až úklid začne, takže zůstanou i verze o sekundu starší (`CLOCK_MARGIN`). Úklid je součástí `optimize`, které soubory sloučí ještě jednou (po zhutnění nic) a po úklidu aktualizuje indexy.

Ověřeno 4. 12. 2026 jen na výřezech dumpů a s falešným modelem: druhý běh nic nepřepočítal a znění, které katalog už nevedl, smazal.

**Ověřeno 13. 12. 2026 na dvou skutečných dumpech** (krok 10.1 fáze 10). Databáze z ověření fáze 9 (celá Sbírka z dumpů z 8. 12. 2026 a šest aktů EU) se aktualizovala z dumpů z 11. 12. 2026, novějších e-Sbírka nevydala. Odstup jsou tedy tři dny, ne měsíc; měsíční zopakuje krok 10.8. Běh `law_update.py --no-download` v obrazu `cpu` (znovu sestaveném z `main`, 4 min) nad kopií databáze:

- **Čas a paměť:** 14 min celkem (import, chunk, katalogy, akty EU z Cellaru, indexer na CPU, zhutnění a indexy), špička paměti procesu 8,5 GiB. Krok `import`, krok `chunk` i indexer běží v jednom procesu, takže číslo je maximum všech kroků. Druhý běh nad týmiž dumpy nic nepřepočítal (7 383 znění beze změny, žádný vektor) a trval 9,6 min se špičkou 4,5 GiB. Zbylé 4 GiB prvního běhu tedy připadají na zápis znění, zhutnění a stavbu indexů, které běh beze změn vynechá. Databáze má i po běhu 3,2 GB (úklid verzí tabulky).
- **Znění:** 22 nových, 19 změněných, 7 342 beze změny (7 336 e-Sbírky a 6 EU), 5 s novou platností z katalogu, 2 stažená. Dump 001 vybral 8 505 znění (dump z 8. 12. vybral 8 494), soubor chunků mají 7 377, 1 128 je bez chunků (viz otevřená otázka 8). Krok `chunk` smazal 7 souborů znění, která z rozsahu vypadla. Tabulka má 182 964 řádků (181 371 chunků Sbírky, 1 224 EU, zbytek historie).
- **Vektory:** spočítáno 141, převzato z databáze 3 484. Nová znění jsou z velké části převzatý text předchozích znění. Na CPU je 141 vektorů otázka minut, takže měsíční běh se do času prvotního naplnění nepřiblíží.
- **Co se mění:**
  - Změněná znění jsou zčásti budoucí znění, která e-Sbírka přepracovala podle další novely (§ 2–17d zákona 200/1994 Sb. k 1. 1. 2027, příloha zákona 634/2004 Sb. ve třech budoucích zněních).
  - Zčásti jde jen o konec platnosti, protože přibylo znění po nich: 386/2025 a 387/2025 Sb. do 31. 12. 2026, 84/2024 Sb. do 31. 1. 2027.
  - Platnost obou dosavadních znění 452/2024 Sb. ukončila e-Sbírka sama ke dni před zrušením aktu (do 13. 12. 2026, zrušen ke 14. 12. 2026).
- **Stažená znění** 109/1994 Sb. a 345/1999 Sb. k 1. 1. 2027 dump 11. 12. vede jen ve stavu `DALSINOV`, bez záznamu `PUBLIKOV`, a přibyla za ně znění k 1. 1. 2030. Novela změnu zřejmě odložila; předchozí znění teď platí do 31. 12. 2029. Takových znění, která mají jen záznam `DALSINOV`, bylo v dumpu z 8. 12. 3, v dumpu z 11. 12. 7. Pojistka proti neúplnému katalogu je nepovažuje za podezřelé, protože dvě stažení jsou pod mezí.
- **Server** nad aktualizovanou kopií (stdio, obraz `cpu`):
  - `changes_since` zákona 200/1994 Sb. ukazuje nová znění s novelami 219/2026 a 215/2026 Sb. a 9 změněných paragrafů.
  - `get_provision` vyhlášky 452/2024 Sb. ke 13. 12. 2026 vrátí text a k 15. 12. 2026 odpoví, že účinné znění chybí.
  - 109/1994 Sb. má znění od 1. 1. 2030.
  - `database_info` uvádí den dat e-Sbírky 12. 12. 2026: je to nejstarší den stažení a nezměněná znění si nechávají den, kdy byl stažen jejich obsah.
- **Stahování:** server dumpů ukončil přenos dumpu 003 v polovině chybou HTTP/2 (`INTERNAL_ERROR`). `download_dumps` takový přenos ohlásí jako `DownloadError` a aktualizaci zastaví (dosavadní dump zůstane). Opakované spuštění stáhne dump celý znovu, protože soubor `.part` se nenavazuje.

Omezení:

- **Měsíční odstup ověřený není.** Dumpy z různých dnů (8. a 11. 12. 2026) přepočítaly 141 vektorů za 14 minut; jak se čísla mění s měsíčním odstupem, ukáže krok 10.8.
- **Indexer držel všechny soubory chunků v paměti** (u celé Sbírky 835 MB JSON) a celý běh `law_update.py` nad celou Sbírkou měl špičku 8,5 GiB. Od kroku 10.6 čte znění po souborech a obraz nastavuje `MALLOC_ARENA_MAX=8` (viz Historie znění).
- **Platnost ze souboru má přednost před katalogem.** Katalog posuzuje jen znění mimo vstup; soubor i katalog vznikají ze stejného dumpu, takže se neliší.
- **Zrušený akt** zůstává v indexu s platností, kterou má jeho poslední znění v dumpu 001. Od kroku 10.3 (13. 12. 2026) končí každé znění zrušeného aktu bez konce účinnosti, které začalo před zrušením, den před zrušením; den zrušení bere `import` z nejnovějšího znění aktu (`esbirka_scope.end_at_repeal`), takže soubory chunků i katalog znění dávají znění stejnou platnost. Znění, které podle dumpu začalo až po zrušení aktu (3 akty v rozsahu, např. 266/2006 Sb.), zůstává beze změny, a konec, který e-Sbírka uvádí, se nepřepisuje, ani když je po zrušení (103/1971 Sb., 270/2024 Sb.).
  - Změřeno na dumpu 001 z 11. 12. 2026: ze 16 298 zrušených aktů (6 965 v typech rozsahu) má poslední konsolidované znění ukončené den před zrušením 15 502; e-Sbírka konsolidovaná znění ukončuje sama (452/2024 Sb. ukončila 13. 12. 2026, den před zrušením). Bez konce zůstávají vyhlášená znění, která podle konvence e-Sbírky nekončí nikdy: 16 284 v katalogu znění, z toho 781 aktů má jen vyhlášené znění. V databázi celé Sbírky to byla dvě znění: 242/2026 Sb. a 244/2026 Sb., nové zákony s časově omezenou platností (zrušeny k 31. 12. 2028 a 31. 12. 2029).
  - U 334 aktů se den zrušení mezi zněními liší; platí ten z nejnovějšího znění, jako při výběru rozsahu.
  - Ověřeno 13. 12. 2026 během `law_update.py --no-download` nad kopií databáze z kroku 10.1 (dumpy z 11. 12., obraz `cpu` z větve kroku): indexer převedl metadata z revize 0 na 1, obě znění dostala konec (242/2026 Sb. do 30. 12. 2028, 244/2026 Sb. do 30. 12. 2029) a přepsala se jako změněná se dvěma převzatými vektory, žádný se nespočítal; ostatních 7 381 znění zůstalo beze změny. Katalog aktů nese 16 298 zrušení. Běh trval 11 min, špička 7,7 GiB. Server nad kopií u 242/2026 Sb. k 1. 6. 2029 odpoví, že akt je zrušen s účinností od 31. 12. 2028; nad databází v revizi 0 odpovídá jako dřív a revizi nemění.
- **Den stažení** (`retrieved_on`) se mění jen u znění ze vstupu. Znění, kterému katalog jen potvrdí nebo změní platnost, si nechá den, kdy byl stažen jeho obsah, takže `data_dates()` (nejstarší den stažení po zdrojích) ukazuje u historie starší den.
- **Přepis znění není transakce.** Řádky znění se nejdřív smažou a pak zapíšou. Přerušený běh opraví opakované spuštění, vektory smazaných řádků ale spočítá znovu.

## Server

Zavedeno 6. 12. 2026 (fáze 6, první část). Server odpovídá přes `LawLibrary` (`src/law_library.py`), která spojuje metadata, tabulku chunků a způsob hledání. Výstup v Markdownu skládá `src/law_presentation.py`.

**Schéma 4 a soubor chunků ve formátu 3.**

- `Act` nese název (`title`). Dump 001 ho má v `akt-název-vyhlášený`. SPARQL endpoint predikát pro název nemá (ověřeno 6. 12. 2026), takže `chunker_esbirka.py` píše prázdný název. Formát 2 se dál čte, název je v něm prázdný.
- Chunk nese své členění (`divisions`: cesta uzlu, označení a nadpis každého strukturního předka). Indexer z něj složí strom znění (`outline.py`) a uloží ho do tabulky `division` v `metadata.sqlite`.
- `metadata.sqlite` má i tabulku `alias`. Indexer do ní přenese `aliases.toml` (`--aliases`). Alias patří jedinému aktu, i když se nebere ohled na velikost písmen a diakritiku.
- Schéma 5 (7. 12. 2026) přidalo sloupec `search_text` s termy pro fulltextový index, jméno analýzy textu v manifestu (viz Způsoby hledání) a tabulky katalogu všech aktů `catalog_act` a `amendment` (viz Katalog všech aktů). Databáze ve starším schématu se musí postavit znovu (`--recreate`).
- Úložiště fragmentů bez názvů aktů krok `chunk` odmítne, `import` ho postaví znovu.

**Nástroje.**

| Nástroj | Co dělá |
|---|---|
| `search_law(query, top_k, act, date)` | Hledá ve zněních účinných ke dni (výchozí dnes), volitelně v jednom aktu. Výsledek nese citaci, označení jednotky, platnost a u rozdělené jednotky číslo části. |
| `get_provision(act, unit, date)` | Celá jednotka („§ 2079“, „2079“, „čl. 5“, „příloha č. 2“, „příloha I“, „bod 12 odůvodnění“, „preambule“) ve znění účinném ke dni, se všemi částmi a poznámkami pod čarou. Končí poslední změnou jednotky, kterou znění obsahuje, a odkazem na `provision_history`, a když jednotka nějaké odkazy má, jejich počtem z ní a na ni s odkazem na `provision_references`. |
| `find_act(query, date)` | Akty podle citace, identifikátoru, aliasu nebo slov z názvu (skloňování se toleruje, diakritika nerozhoduje), u každého znění účinné ke dni. Zvlášť nejvýš deset dalších aktů z katalogů zdrojů, jejichž text databáze nemá. |
| `act_structure(act, date, heading)` | Členění znění s rozsahem jednotek, volitelně jen prvky s nadpisem obsahujícím daná slova i s jejich předky. |
| `changes_since(since, act, until)` | S aktem: jeho znění, která mezi dny nabyla účinnosti, u každého novely, ze kterých vzniklo, a jednotky změněné, nové a zrušené mezi zněními účinnými k oběma dnům (podle otisku obsahu), u každé jednotky citace novel, které ji mezi dny změnily (z historie jednotek). Bez aktu: všechna taková znění v databázi. |
| `provision_history(act, unit)` | Změny jednotky od nejnovější: den účinnosti, druh (vložení, změna, zrušení, oprava) a novela s citací a názvem, i změny, které ještě nenabyly účinnosti (viz Historie ustanovení). |
| `provision_references(act, unit, direction, date)` | `outgoing` (výchozí): na co jednotka ve znění účinném ke dni odkazuje, po aktech, u každého cíle jednotka (nebo celý předpis, prováděcí předpis) s citací z textu. `incoming`: které jednotky znění účinných ke dni odkazují na jednotku, bez jednotky na předpis jako celek, po aktech; akt mimo databázi jmenuje katalog (viz Odkazy mezi ustanoveními). |
| `database_info()` | Počet aktů a znění, pro každý zdroj den, ke kterému jsou jeho data jistě aktuální, a způsob hledání. |

- **Akt** se jmenuje citací, identifikátorem nebo aliasem. Pro nástroje, které čtou jeden akt, se akt podle slov z názvu nevybírá: shoda slov je jen přibližná, takže server odpoví nabídkou aktů a požádá o citaci.
- **Účinné znění** vybírají všechny nástroje stejně (`effective_version`): vyhlášený text platí, jen když žádné konsolidované znění není účinné. Vyhlášený text nemá konec účinnosti, takže když akt dostane první konsolidované znění a vyhlášený text zůstane v indexu jako historie, podle dat by ke dni platila obě. Hledání proto z rozsahu vyřadí znění, před kterými má ke dni přednost jiné znění téhož aktu (`SearchScope.superseded`); bez aktu je vybere z účinných znění všech aktů (`versions_effective_on`).
- **Filtry** skládá server z hodnot z databáze (`act_id`, den) a uzavírá je jako literály. Text volajícího se do nich nedostane, takže apostrof nic nerozbije.
- **Zdroj** se v textech serveru nejmenuje natvrdo. Jméno zdroje (`SOURCE_NAMES_GENITIVE`: „data e-Sbírky“, „v katalogu EUR-Lexu“) a upozornění (`SOURCE_NOTICES`) jsou tabulky v `law_presentation.py` podle `source_system`, bez větvení. Text předpisu EU (`get_provision`, `act_structure`) končí upozorněním: zdroj EUR-Lex, © Evropská unie, CC BY 4.0, text převeden z formátu Formex a rozdělen na jednotky, závazný je jen text zveřejněný v Úředním věstníku EU, konsolidované znění slouží pouze pro informaci. Výsledky hledání nesou upozornění každého zdroje svých výsledků jednou na konci (`SearchResult.source_systems`). E-Sbírka upozornění nemá. Instrukce serveru a popisy nástrojů mají příklady z obou zdrojů (`nařízení (EU) 2016/679`, `GDPR`, `32016R0679`, `bod 12 odůvodnění`).
- **Způsob hledání** se volí při spuštění (`--search`, `LAW_SEARCH`) ze seznamu `SEARCH_METHODS` v `src/law_search.py`: `vector` (výchozí), `fulltext` a `hybrid` (viz Způsoby hledání).

**Omezení.**

- **Historie je jen to, co databáze má.** Znění účinné k minulému dni server najde, jen když ho indexer zaindexoval: od kroku 10.6 jsou to znění účinná od začátku historie (výchozí 1. 1. 2020, viz Historie znění). K dřívějšímu dni server vypíše znění, která databáze má.
- **Srovnání jednotek** v `changes_since` potřebuje obě znění. Když jedno chybí, server vypíše jen seznam znění a řekne, proč jednotky nesrovnal.
- **Akty mimo databázi** (novely, zrušené předpisy, úřední list) server zná jen z katalogu: název, citaci a vazby novel. Jejich text nemá.
- **Názvy aktů ze SPARQL** jsou prázdné. Akt, jehož soubor chunků vznikl přes `chunker_esbirka.py`, najde `find_act` podle slov jen s katalogem (`--acts`); jinak jen citací, identifikátorem nebo aliasem.
- **Zkratky** jsou ruční seznam asi dvaceti aktů v `aliases.toml`.

## Katalog všech aktů

Zavedeno 7. 12. 2026 (fáze 6, druhá část, varianta C). Index nese jen akty v rozsahu; katalog zná všechny akty, které e-Sbírka vede, aby server uměl říct, co je akt mimo databázi, který akt mění a kterými novelami vzniklo znění.

```bash
# Dumpy 002 (akty, 5 MB) a 007 (konsolidační vazby, 20 MB) ve stejném adresáři jako ostatní
uv run python src/esbirka_load.py acts dumps --output esbirka/acts.json
uv run python src/indexer.py esbirka/chunks/*.json --db ./law_db --catalog esbirka/catalog.json \
  --acts esbirka/acts.json
```

- **Akty** z dumpu 002 (`PravniAkt`): citace a název (`akt-název-vyhlášený`) každého aktu. K 7. 12. 2026 je jich 46 130 a všechny mají název: Sbírka zákonů 31 245, úřední list 12 621 (`ul1` 9 898, `ul0` 2 723) a Sbírka mezinárodních smluv 2 264.
- **Novely** z dumpu 007 (`PravniAktKonsolidacniVazba`, 726 169 vazeb mezi fragmenty novely a měněného aktu). Měněný akt je akt cílového fragmentu, u vazby bez cíle akt zdrojového fragmentu; vazba aktu na sebe sama se vynechá. Z vazeb zbude 38 158 trojic (novela, měněný akt, den účinnosti změny).
- **Znění a novela se párují podle dne:** znění vzniklo z novel, jejichž změny nabyly účinnosti dnem, kdy znění začalo platit. Ověřeno 7. 12. 2026 na korpusu v1: všech 11 konsolidovaných znění začíná dnem, který dump 007 uvádí u některé novely jejich aktu.
- `esbirka_load.py acts` zapíše katalog jako JSON (`act_catalog.py`, `format_version` 1). Indexer ho s `--acts` přenese do tabulek `catalog_act` a `amendment` v `metadata.sqlite` a nahradí tím předchozí katalog téhož zdroje (`source_system` katalogu); katalogy jiných zdrojů zůstanou. Novela patří zdroji, jehož katalog vede měnící nebo měněný akt: zdroje si akty navzájem nemění a měnící akt katalog vede vždy (na databázi celé Sbírky 10. 12. 2026 žádná z 38 160 novel nemá měnící ani měněný akt mimo katalog), takže novela aktu, který katalog nevede, se nahradí také. Bez `--acts` katalog nechá být.

**Co z něj server odpoví.**

- `find_act` vypíše za akty databáze zvlášť akty katalogu, jejichž text databáze nemá, nejvýš deset (podle slov najde katalog stovky aktů, kratší názvy jsou první).
- Akt databáze s prázdným názvem (soubor chunků ze SPARQL) najde `find_act` podle názvu z katalogu a vypíše ho mezi akty databáze.
- Nástroj, který čte jeden akt (`get_provision`, `act_structure`, `search_law` s aktem, `changes_since`), na akt, který databáze nemá, ale katalog ho jmenuje přesně (citací, identifikátorem nebo aliasem), odpoví, co je to za akt a které akty mění (`ActOutsideDatabaseError`). Podle slov z názvu ho nevybírá, stejně jako akty databáze.
- `changes_since` s aktem uvede u každého znění novely, které tím dnem nabyly účinnosti.
- Hledání podle slov prochází názvy všech aktů katalogu, trvá asi 0,4 s na dotaz (skládání názvů bez diakritiky; zrychlené 7. 12. 2026 ze 0,8 s tabulkou pro `str.translate`).

**Omezení.**

- Den zrušení vede katalog od kroku 10.3 (13. 12. 2026): dump 002 ho nemá, krok `acts` ho proto čte z nejnovějšího znění v dumpu 001 (katalog aktů ve formátu 2, `repeals`; v databázi `catalog_act.repealed_on`, revize metadat 1). `find_act`, odpověď na akt mimo databázi a chybějící znění uvedou u zrušeného aktu „zrušen s účinností od …“, i u zrušení k budoucímu dni. Databáze v revizi 0 den zrušení nezná a nástroje odpovídají jako dřív. Akty EU den zrušení nemají.

## Historie ustanovení

Zavedeno 13. 12. 2026 (fáze 10, krok 10.4). Katalog aktů nese i změny jednotek: kdy a kterou novelou byla jednotka vložena, změněna, opravena nebo zrušena. Server je ukáže nástrojem `provision_history`, poslední změnou u `get_provision` a novelami u jednotek v `changes_since`.

- **Zdroj** jsou konsolidační vazby dumpu 007 (`esbirka_act_dump.unit_changes_from_items`). Jednotku vazby určí cesta jejího fragmentu (cílového, u vazby bez cíle zdrojového): první segment `par_` nebo `cl_`, jinak první segment `priloha_`. Druh a číslo se berou ze segmentu (`par_2549a` → paragraf `2549a`), takže jednotka je nezávislá na znění i na tom, jak se mezitím přečíslovaly části a hlavy nad ní.
- **Jedna změna za jednotku, den a novelu.** Vazby jedné novely na jednu jednotku v jeden den se sloučí (§ 757 OZ k 1. 1. 2026: patnáct vazeb, jedna změna). Druh změny: `VKLADA` na fragment, který je jednotkou samou, je vložení, `ZRUSCAST` ze zdroje, který je jednotkou samou, je zrušení (obojí v jeden den je změna), samé `OPRAVRED` je oprava, všechno ostatní je změna. Vazba mimo jednotku (poznámky pod čarou, `prefix`) a vazba aktu na sebe sama se vynechají.
- **Uložení:** katalog aktů ve formátu 3 (`unit_changes`; formát 1 a 2 se čtou bez nich), v databázi tabulka `unit_change` (revize metadat 2), nahrazovaná po zdrojích jako katalog. Akty EU změny jednotek nemají; server pak řekne, že žádnou změnu nezná, a proč to může být, bez větvení podle zdroje. Nad databází starší revize `provision_history` poradí spustit `law_update.py`, `get_provision` a `changes_since` odpovídají jako dřív.
- **Odchylka od plánu:** katalog aktů dostal formát 3 (formát 2 už spotřeboval krok 10.3) a druhy změn jsou čtyři. `ZAMENUJE` (záměna slov) je změna; `PRECISLUJE` míří v dumpu jen na části jednotek (odstavce, písmena), přečíslování celé jednotky se v datech neobjevuje.

**Změřeno na dumpech z 11. 12. 2026 a databázi celé Sbírky z kroku 10.3:**

- Krok `acts` zapíše 141 023 změn jednotek (změna 116 129, vložení 12 947, zrušení 11 157, oprava 790), za 57 s a s 0,5 GiB paměti; `acts.json` naroste z 28 na 53 MB.
- Z 500 403 vazeb na akty databáze (mimo vazby aktu na sebe) má jednotku 470 461 (94 %); zbytek jsou poznámky pod čarou (22 803), fragmenty `norma` bez jednotky, `prilohy` a `prefix`. Z vazeb, jejichž cesta jednotky v databázi je (421 tis.), má jiné číslo než chunk 610 (0,1 %): články číslované římsky (`cl_1` je „Čl. I“) a paragrafy, jejichž číslo chunker vzal z textu jinak než cesta (`par_18a` jako § 18). Dalších 22 865 vazeb míří na jednotku, která v databázi je pod jinou cestou (přečíslované části a hlavy), 26 686 na jednotky, které databáze nemá (zrušené dřív, než začala historie).
- **Křížová kontrola s otisky** (`compare_units` po sobě jdoucích konsolidovaných znění v databázi, 286 dvojic, skoro všechny dnešní a budoucí znění): z 1 447 změn katalogu u jednotek obou znění se 1 442 (99,7 %) mezi zněními opravdu liší. Naopak z 1 864 lišících se jednotek má změnu v katalogu 1 442 (77 %); u pěti minulých dvojic 45 ze 48. Chybějí vazby, ne pravidlo: např. § 2a zákona 586/1992 Sb. se ve znění od 1. 1. 2027 liší novelou 180/2026 Sb., ale dump 007 pro tu změnu žádnou vazbu nemá; 72 budoucích znění nemá v dumpu vazbu žádnou.
- **Ověřeno během `law_update.py --no-download`** nad kopií databáze z kroku 10.3 (obraz `cpu` z větve kroku, 13. 12. 2026): indexer převedl metadata z revize 1 na 2 a uložil 141 023 změn jednotek; všech 7 383 znění zůstalo beze změny a žádný vektor se nespočítal. Běh trval 10,5 min, špička 4,5 GiB; `metadata.sqlite` má 48 MB. Server přes stdio: `provision_history` u § 115 OZ uvede zrušení novelou 460/2016 Sb. k 28. 2. 2017, u § 2549a OZ vložení novelou 111/2018 Sb. a zrušení novelou 374/2022 Sb., u § 57 zákona o DPH devět novel od roku 2005; `get_provision` u § 757 OZ končí změnou novelou 268/2025 Sb. k 1. 1. 2026; `changes_since` zákona o daních z příjmů k 2. 1. 2027 uvede novelu 180/2026 Sb. u jednotek, které ji v katalogu mají.

**Omezení.**

- Historie je tak úplná, jak úplné jsou konsolidační vazby e-Sbírky; u budoucích znění jich část chybí (viz výše). `provision_history` proto nemusí uvést každou novelu a `get_provision` může uvést starší poslední změnu.
- Jednotka se pojmenuje číslem ze segmentu cesty. Článek číslovaný římsky (0,1 % vazeb) se v historii jmenuje arabsky a na dotaz „čl. I“ se nenajde.
- Přečíslovaná jednotka má historii pod každým svým číslem zvlášť.

## Odkazy mezi ustanoveními

Zavedeno 13. 12. 2026 (fáze 10, krok 10.5). Znění nese odkazy svých jednotek z dumpu 008: na které jednotky a předpisy jednotka odkazuje. Server je vypíše nástrojem `provision_references` v obou směrech a jejich počet připojí ke `get_provision`.

- **Zdroj** je dump 008 (`esbirka_reference_dump.references_from_item`). Záznam spojuje zdrojový fragment znění (s číslem dokumentu znění) se seznamem cílů. Jednotku zdroje i cíle určí cesta uzlu stejným pravidlem jako u historie ustanovení (`esbirka_unit_path`). Cíl se jmenuje aktem a jednotkou, bez znění: odkaz platí pro předpis. Cíl bez cesty uzlu (`…/dokument`) je předpis jako celek.
- **Vynechá se:**
  - záznam bez zdroje,
  - odkaz na poznámku pod čarou (`POZNAMKA`, text poznámky je v chunku),
  - zdroj mimo jednotku (úvodní věta sdělení, `prefix`),
  - cíl uvnitř aktu, ale mimo jednotku (část, hlava, poznámka),
  - odkaz uvnitř vlastní jednotky („podle odstavce 1“).
- **Druhy:** `PROVADECI` je prováděcí předpis jednotky (`provadeci`), všechny ostatní typy jsou prostý odkaz (`odkaz`). Typ 008 rozlišuje víc (v aktu, jiný akt, jiný předpis jako celek, předpis EU…), ale to říká už cíl.
- **Cesta dat:**
  - `import` uloží odkazy z dokumentů vybraných znění do tabulky `unit_reference` v `fragments.sqlite`, stejně jako uzly dumpu 003.
  - `chunk` je zapíše do souboru chunků ve formátu 4 (`references`; formáty 2 a 3 se čtou bez odkazů). Opakovaný odkaz se čte jednou, s citací prvního výskytu.
  - Indexer je registruje se zněním do tabulky `unit_reference` (revize metadat 3), takže zůstávají i u znění v historii. Při každém běhu se nahradí, vektory se kvůli nim nepřepočítávají.
- **Server:**
  - `outgoing` čte znění účinné ke dni.
  - `incoming` čte znění, která se ke dni čtou: účinná, bez vyhlášeného textu vedle konsolidovaného znění, stejně jako hledání. Akt, který zná jen katalog, se přijme.
  - Nad databází starší revize `provision_references` poradí spustit `law_update.py`. `get_provision` pak počet odkazů neuvede.

**Změřeno na dumpech z 11. 12. 2026 a databázi celé Sbírky z kroku 10.4:**

- **Celý dump 008:** 12 164 134 záznamů. Podle typu:

  | Typ | Záznamů |
  |---|---|
  | `INTUSTAN` | 5,23 mil. |
  | `JINYPRED` | 4,04 mil. |
  | `JINEUSTAN` | 1,31 mil. |
  | `POZNAMKA` | 1,08 mil. |
  | `PREDPEU` | 315 tis. |
  | `PROVADECI` | 121 tis. |
  | `JINEUSTAN_EU` | 58 tis. |
  | `NADRSBIR`, `LEGZKR`, `NENPRED` | 2 241 |

  Jeden průchod dumpem trvá 73 s.
- **Ze znění v rozsahu** (8 505) vede 902 885 záznamů, z toho 224 245 ze zdroje mimo jednotku. Po pravidlech výše zbude 224 684 různých odkazů (znění, zdrojová jednotka, cíl, druh):
  - 150 112 míří na jednotku, 74 572 na předpis jako celek;
  - 129 745 míří do téhož aktu, 90 786 na jiný akt katalogu a 4 153 na předpis EU, který e-Sbírka jmenuje vlastním identifikátorem (`eu/2002/6`).
  - Odkazů uvnitř vlastní jednotky, které se vynechají, je 230 523.
- **Uložení:**
  - Import uloží 388 109 řádků (i s opakováními) a `fragments.sqlite` naroste o 31 MB (1 278 → 1 310 MB).
  - V databázi je 220 530 odkazů v 5 774 zněních ze 7 383; zbytek znění nemá žádný odkaz. Z nich 453 je prováděcích a 70 433 míří na předpis jako celek.
  - `metadata.sqlite` naroste ze 48 na 85 MB.
- **Ověřeno během `law_update.py --no-download`** nad kopií databáze z kroku 10.4 (obraz `cpu` z větve kroku, 13. 12. 2026).
  - Indexer převedl metadata z revize 2 na 3. Všech 7 383 znění zůstalo beze změny a žádný vektor se nespočítal.
  - Běh trval 13,3 min, špička 4,5 GiB.
- **Server přes stdio:**
  - `provision_references` incoming u § 2 správního řádu uvede § 3 a § 177 téhož zákona.
  - Incoming u § 1843 OZ uvede § 15f zákona o podnikání na kapitálovém trhu, § 1844a až § 1849 OZ a § 49 a § 604 zákona o investičních společnostech.
  - Outgoing u § 2519 OZ uvede třináct paragrafů OZ s citací z textu.
  - Outgoing u přílohy č. 2 zákona 136/2015 Sb. uvede zákony jako celek.
  - Incoming bez jednotky u OZ uvede akty a jejich jednotky, které jmenují OZ jako celek.
  - `get_provision` u § 1843 OZ končí řádkem „Odkazy jednotky: 4 z ní, 7 na ni ze znění účinných ke dni“.

**Omezení.**

- Odkazy jsou jen ty, které e-Sbírka v textu vyznačila, a to zdaleka nejsou všechny. Znění OZ účinné od 1. 1. 2026 jich má 731 v 354 paragrafech, z toho 221 v § 3080 (seznam zrušených předpisů). U většiny jednotek tedy prázdný výpis neznamená, že jednotka na nic neodkazuje; výstup to říká.
- Předpisy EU jmenuje e-Sbírka vlastním identifikátorem, který se neshoduje s identifikátorem aktu z EUR-Lexu. Takový cíl se ukáže identifikátorem a citací z textu, ne jako akt databáze.
- Odkazy na jednotku se hledají jen ve zněních, která databáze má (viz Historie je jen to, co databáze má).
- Jednotka se jmenuje číslem z cesty uzlu jako u historie ustanovení: článek číslovaný římsky má arabské číslo.

## Historie znění

Zavedeno 13. 12. 2026 (fáze 10, krok 10.6, otevřená otázka 1). Databáze nese vedle znění účinných dnes a budoucích i minulá znění, takže server odpovídá k minulému dni nad zněním, které tehdy platilo.

- **Rozsah:** `esbirka_scope.History(since, repealed_acts)`.
  - K výběru (`VersionScope`) přidá minulá konsolidovaná znění aktů v rozsahu, která byla účinná v některý den od začátku historie.
  - Vyhlášené znění přidá jen u aktu bez konsolidovaných znění (smlouvy), stejně jako u účinného znění.
  - S `repealed_acts` vybere i akty zrušené do dne výběru, s jejich zněními od začátku historie. Jejich platnost končí dnem před zrušením (viz Zrušené akty).
- **Rozhodnuto 13. 12. 2026:** historie od 1. 1. 2020 bez zrušených aktů (`DEFAULT_HISTORY_FROM`). Rozsah je nastavitelný, takže databáze se dá přegenerovat:
  - `law_update.py` (i `esbirka_load.py import`) bere `--history-from DEN`, `--no-history` a `--repealed-acts`.
  - Dřívější začátek nebo zrušené akty doplní další běh: indexer přidá nová znění a vektory spočítá jen pro texty, které databáze nemá.
  - Pozdější začátek nebo vynechání zrušených aktů potřebuje `--recreate`. Znění, která ze vstupu vypadnou, zůstávají v databázi jako historie a katalog je nemaže, protože je e-Sbírka dál vyhlašuje.
  - Historie je součást rozsahu každého běhu, takže ji měsíční aktualizace zachová. Výchozí začátek je pevné datum, ne „posledních N let“, aby se rozsah s měsícem neposouval.
- **Indexer po souborech:** indexer dřív držel celý vstup v paměti (835 MB JSON celé Sbírky, špička aktualizace 8,5 GiB). Teď vstup nejdřív celý přečte a zkontroluje, ale zapamatuje si jen, které soubory patří ke kterému znění. Soubory znění přečte znovu, až ho zapisuje, takže vadný soubor dál nic nezmění a v paměti je jen jedno znění.

**Změřeno na dumpech z 11. 12. 2026** (dump 001 a celý dump 003, 4 min; rozsah k 13. 12. 2026). Nové vektory jsou odhad: jednotky znění, které dnešní rozsah nemá, podle otisku jejich fragmentů z dumpu 003, navýšené o 5 %, o které otisk podhodnocuje dnešní rozsah (139 tis. proti 146 tis. spočítaným vektorům). Velikosti jsou přepočtené z dnešní databáze: 16,4 kB na řádek tabulky, 5,25 kB souborů chunků na jednotku, 424 B na text a 190 B na uzel ve `fragments.sqlite`. Čas na GPU počítá s rychlostí prvotního naplnění, 16 textů za sekundu.

| Rozsah | Akty | Znění | Jednotky | Různé texty (fragment-id) | Nové vektory | GPU | Databáze | Soubory chunků | `fragments.sqlite` |
|---|---|---|---|---|---|---|---|---|---|
| Dnes (bez historie) | 8 224 | 8 505 | 178 tis. | 1,93 mil. | – | – | 3,0 GB | 0,9 GB | 1,3 GB |
| Od 2020 | 8 224 | 13 157 | 559 tis. | 2,08 mil. | 37 tis. | 40 min | 9,4 GB | 2,9 GB | 2,1 GB |
| Od 2020 se zrušenými | 9 777 | 14 979 | 584 tis. | 2,32 mil. | 55 tis. | 1 h | 9,9 GB | 3,1 GB | 2,3 GB |
| Od 2014 | 8 224 | 16 244 | 811 tis. | 2,20 mil. | 59 tis. | 1 h | 13,7 GB | 4,3 GB | 2,6 GB |
| Od 2014 se zrušenými | 10 222 | 19 081 | 866 tis. | 2,56 mil. | 88 tis. | 1,5 h | 14,6 GB | 4,5 GB | 2,9 GB |
| Vše (od 1918) | 8 224 | 23 439 | 1,32 mil. | 2,47 mil. | 112 tis. | 2 h | 22 GB | 6,9 GB | 3,6 GB |
| Vše se zrušenými | 15 162 | 40 683 | 1,92 mil. | 4,06 mil. | 292 tis. | 5 h | 32 GB | 10 GB | 5,4 GB |

- **Databáze roste řádky, ne vektory.** Každá jednotka každého znění má vlastní řádek s textem a vektorem i tehdy, když vektor převzala. Historie od 2020 má třikrát víc jednotek než dnešní rozsah, ale jen o čtvrtinu víc různých textů.
- **Zrušené akty** přidají u historie od 2020 1 553 aktů. Většina zrušených aktů skončila před rokem 2014: celá historie se zrušenými má o 6 938 aktů a 17 tis. znění víc.

**Ověřeno 13. 12. 2026 naplněním historie od 2020** nad kopií databáze z kroku 10.5 (celá Sbírka a šest aktů EU, dumpy z 11. 12. 2026). Běh `law_update.py --no-download --device cuda` v obrazu `cuda` z větve kroku na RTX 4070:

- **Výběr a skládání:** 13 157 znění (6,09 mil. uzlů, 2,08 mil. textů, 1,44 mil. odkazů), 12 028 souborů chunků s 582 714 chunky. Přeskočeno 1 129 znění bez jednotek (dosud 1 128; viz otevřená otázka 8).
- **Indexer:** 4 646 nových znění, 7 388 beze změny, žádné změněné ani stažené. Spočítáno 34 049 vektorů (odhad 37 tis.), převzato 366 827. Sedm chunků model zkrátil na kontext (dlouhé přílohy, např. 134/1998 Sb. k 1. 1. 2023). Tabulka má 583 840 řádků.
- **Velikosti** podle odhadu: databáze 9,2 GB (odhad 9,4), soubory chunků 3,0 GB (2,9), `fragments.sqlite` 2,2 GB (2,1).
- **Čas:** 1 h 50 min. Import 8 min, chunk 3 min, katalog aktů 1 min, embedding 57 min, zbytek zápis 4 646 znění a indexy. Embedding běžel asi 10 textů za sekundu, ne 16 jako při prvotním naplnění: indexer vektorizuje po zněních a nové znění historie má v průměru jen 11 nových textů, takže dávky GPU jsou malé.
- **Paměť: špička 19,7 GB** (prvotní naplnění bez historie 4,6 GB).
  - Import, chunk a katalog aktů zvlášť zůstaly pod 0,5 GB. Otisky, zhutnění, fulltextový a ANN index nad hotovou tabulkou pod 2,1 GB.
  - Paměť rostla se zápisy znění. Simulace bez modelu (stejných 4 646 znění znovu přečtených a zapsaných přes `ChunkTable`) narostla na 12,4 GB a kolem 3 000 zápisů se ustálila.
  - Omezení cache LanceDB (`lancedb.Session` s 256 MB pro indexy i metadata) nepomohlo: 5,4 GB po 1 500 zápisech proti 4,8 GB bez něj.
  - Pomohlo omezení arén glibc: vlákna LanceDB dostávají vlastní arény (až osm na jádro) a uvolněná paměť v nich zůstává. Po 1 500 zápisech:

    | `MALLOC_ARENA_MAX` | Paměť | Čas zápisů |
    |---|---|---|
    | výchozí | 4,8 GB | 679 s |
    | 8 | 2,8 GB | 770 s |
    | 2 | 1,8 GB | 1 141 s |

  - S osmi arénami měla celá simulace (4 646 zápisů, zhutnění a indexy) špičku 6,7 GB a zápisy trvaly o 20 % déle. Obraz proto nastavuje `MALLOC_ARENA_MAX=8`; s modelem (asi 3 GB) se špička naplnění odhaduje na 10 GB. Celé naplnění s tímto nastavením znovu změřené není.
- **Server** nad naplněnou kopií (obraz `cpu`, stdio):
  - `get_provision` § 6 zákona o DPH k 1. 1. 2021 vrátí znění od 1. 1. 2021 do 30. 9. 2021 s limitem obratu 1 000 000 Kč, bez data znění od 1. 1. 2026.
  - `changes_since` zákoníku práce za rok 2023 ukáže tři znění s novelami 167/2023, 281/2023 a 413/2023 Sb. a 37 změněných a nových paragrafů s novelami.
  - `search_law` v zákoně o DPH k 1. 6. 2021 hledá ve znění od 1. 1. 2021.
  - `get_provision` OZ k 1. 1. 2015 odpoví, že znění chybí, a vypíše znění od 1. 12. 2018 (účinné 1. 1. 2020) dál.
  - `database_info`: 7 102 aktů, 12 034 znění.
- **Doba hledání** (vektorové hledání na CPU včetně vektoru dotazu, medián šesti dotazů; obě databáze měřené střídavě dvakrát): bez historie 116–140 ms, s historií 126–151 ms, k dnešku i k 1. 3. 2020. Filtr podle platnosti před ANN se třemi násobky řádků prakticky nezpomalí.

## Způsoby hledání

Zavedeno 7. 12. 2026 (fáze 6, druhá část).

**Fulltext.** Tokenizéry LanceDB češtinu neskloňují (stemmery tantivy češtinu nemají), proto se text analyzuje v Pythonu (`src/fulltext_analysis.py`): slova malými písmeny projdou lehkým českým stemmerem (`src/czech_stemmer.py`, light stemmer Dolamic a Savoy, jaký má i Lucene) a pak ztratí diakritiku. Stemmer zná pádové koncovky i bez diakritiky, takže dotaz „vlastnickeho“ dostane stejný kmen jako text „vlastnického“; přivlastňovací „ův“ bez diakritiky ne, protože „uv“ by ze „smlouv“ udělalo „smlo“.

- Indexer uloží termy embed textu do sloupce `search_text` a LanceDB nad ním staví fulltextový index, který termy jen dělí mezerou (`ChunkTable.build_fulltext_index`). Server stejně analyzuje dotaz a řadí podle BM25.
- **Databáze nese jméno analýzy** v manifestu (`analyzer`, nyní `cs-light-1`; schéma 5). Indexer databázi s jinou analýzou nedoplní, server nad ní fulltextové ani hybridní hledání nespustí a poradí ji postavit znovu. Změna analýzy je nové jméno.
- **Ověřeno na češtině:** testy hledají „kupni smlouvy“ v textu „Kupní smlouva“. Na sadě v1 má kategorie dotazů bez diakritiky ve fulltextu nDCG@10 0,754, skoro jako vektorové hledání (0,825).
- Známé slabiny stemmeru: vkladné e se pozná jen na konci kmene, takže „nájem“ a „nájmu“ dají různé kmeny („naj“, „najm“); stop slova se nevynechávají, BM25 je jen podle IDF tlumí.

**Hybridní hledání** (`HybridSearch`) vezme od vektorového a fulltextového hledání po 50 kandidátech a sloučí je reciproční fúzí pořadí (RRF, k = 60, obě pořadí se stejnou vahou). Podobnost výsledku je z vektorového hledání, BM25 se jako podobnost neukazuje.

**Vyhodnocení způsobu hledání.** `tools/evaluate_embedding.py --search vector|fulltext|hybrid` zaindexuje korpus indexerem do dočasné databáze (i s fulltextovým a ANN indexem) a dotazy položí způsobem ze `SEARCH_METHODS`, takže měří přesně to, co dělá server. Bez `--search` (`exact`) hledá jako dřív přesně v paměti; tak se dál porovnávají modely. Záznam nese v `search` způsob, podobnost, analýzu textu a druh ANN indexu.

Změřeno 7. 12. 2026, `bge-m3` (revize `5617a9f6…`) přes sentence-transformers na RTX 4070, korpus v1, dotazy v1. Záznamy jsou v `evaluation/results/BAAI-bge-m3/`.

| Způsob | ANN index | nDCG@10 | R@1 | R@5 | R@10 | R@20 | MRR@10 | Dotaz | Záznam |
|---|---|---|---|---|---|---|---|---|---|
| přesně v paměti | – | 0,756 | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | | `20261201T201138Z…` |
| vector | IVF_PQ | 0,701 | 0,533 | 0,800 | 0,842 | 0,887 | 0,657 | 11 ms | `20261207T024116Z…` |
| vector | IVF_SQ + refine 5 | **0,756** | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | 11 ms | `20261207T030419Z…` |
| fulltext | – | 0,451 | 0,321 | 0,512 | 0,583 | 0,637 | 0,410 | 3 ms | `20261207T024325Z…` |
| hybrid | IVF_PQ | 0,643 | 0,458 | 0,742 | 0,812 | 0,892 | 0,594 | 15 ms | `20261207T024535Z…` |
| hybrid | IVF_SQ + refine 5 | 0,667 | 0,458 | 0,742 | 0,883 | 0,921 | 0,605 | 15 ms | `20261207T030629Z…` |

nDCG@10 po kategoriích (IVF_SQ):

| Způsob | lay | legal_term | paraphrase | keyword | no_diacritics | english | cross_act | article_or_attachment |
|---|---|---|---|---|---|---|---|---|
| vector | **0,69** | 0,74 | **0,41** | **0,69** | 0,83 | **0,75** | **1,00** | **0,95** |
| fulltext | 0,20 | 0,66 | 0,07 | 0,31 | 0,75 | 0,00 | 0,91 | 0,71 |
| hybrid | 0,42 | **0,77** | 0,31 | 0,52 | **0,85** | 0,64 | 0,98 | 0,86 |

- **Výchozí zůstává vektorové hledání** (rozhodnuto 7. 12. 2026). Hybrid pomůže jen u právních termínů a dotazů bez diakritiky, u laických dotazů, hesel a parafrází ztrácí víc. Fulltext sám neodpovídá na parafráze a anglické dotazy vůbec.
- **Menší váha fulltextu hybrid nezachrání.** Pokus nad toutéž databází (přesné vektory, bez záznamu): váha fulltextu 1 dává nDCG@10 0,667–0,673, 0,5 dává 0,699, 0,3 dává 0,723 a 0,2 dává 0,744. S klesající vahou se hybrid jen blíží vektorovému hledání (0,756), nepředběhne ho; počet kandidátů (20, nebo 50) nerozhoduje. Váhu laděnou na téže sadě by navíc nešlo věřit, proto hybrid zůstává s rovnými vahami jako volba.
- Sada v1 je psaná pro výběr modelu, hesel a přesných termínů má málo. Kde by fulltext pomohl nejvíc (číslo jednotky, vzácné slovo, citace), sada nezkouší. Výsledek může změnit jiná sada dotazů.

**ANN index.** Zjištěno 30. 11. 2026, že hledání přes `IVF_PQ` vrací slabé výsledky. Příčina (dohledáno 7. 12. 2026) je produktová kvantizace: 64 podvektorů po 16 dimenzích s 8 bity zkreslí vzdálenosti vektorů `bge-m3` tak, že pořadí blízkých kandidátů neodpovídá. Větší `nprobes` nepomohl, přepočet kandidátů (`refine_factor`) ano. Metrika za tím nebyla: index i dotaz byly kosinové (index s jinou metrikou LanceDB nepoužije a hledá přesně).

Pokus na tabulce o velikosti Sbírky (179 512 řádků: vektory korpusu v1 a 37 kopií se šumem, 120 dotazů sady v1, filtr podle účinnosti; recall = podíl přesných prvních 20 chunků, které index najde):

| Index | recall@20 | nejhorší dotaz | Stavba | Dotaz |
|---|---|---|---|---|
| bez indexu (přesně) | 1,000 | 1,00 | – | 728 ms |
| IVF_PQ 256 oddílů, 64 podvektorů | 0,333 | 0,00 | 22 s | 8 ms |
| IVF_PQ + refine 10 | 0,645 | 0,00 | 22 s | 9 ms |
| IVF_PQ + nprobes 40 + refine 10 | 0,661 | 0,00 | 22 s | 11 ms |
| IVF_HNSW_SQ | 0,658 | 0,00 | 7 s | 9 ms |
| IVF_HNSW_SQ + refine 5 | 0,904 | 0,00 | 7 s | 10 ms |
| IVF_SQ | 0,982 | 0,90 | 4 s | 11 ms |
| **IVF_SQ + refine 5** | **1,000** | **1,00** | 4 s | 12 ms |

- Kopie se šumem tvoří shluky blízkých vektorů, takže pokus je na ANN přísnější než skutečná Sbírka. Na korpusu v1 (4 724 řádků) dává IVF_SQ s přepočtem stejné metriky jako přesné hledání.
- Počet oddílů volí LanceDB podle počtu řádků; indexer ho už nenastavuje.
- Index se staví i nad tabulkou o pár řádcích. Když se postavit nepodaří, indexer to vypíše jako varování a server hledá přesně.

**Reranker.** Změřeno 7. 12. 2026 pokusem nad databází korpusu v1 (přesné vektory, uložené vektory dotazů `bge-m3`, dotazy v1), bez záznamu v `evaluation/results/`, protože vyhodnocovací nástroj reranker nezná. Model `BAAI/bge-reranker-v2-m3` (revize `953dc6f6…`) přes `CrossEncoder` ze sentence-transformers čte dvojici dotaz a embed text chunku (záhlaví, cesta členěním a text), okno 1 024 tokenů. Kandidáty dává první krok, přeřazené chunky se pak jako vždy sloučí do jednotek. Čas je jen přeřazení, na RTX 4070 v float16 a dávkách po 16.

| První krok | Kandidátů | nDCG@10 | R@1 | R@5 | R@10 | R@20 | MRR@10 | Přeřazení (medián / max) |
|---|---|---|---|---|---|---|---|---|
| vector bez rerankeru | – | 0,756 | 0,575 | 0,858 | 0,904 | 0,950 | 0,713 | – |
| vector | 40 | **0,786** | 0,604 | 0,863 | 0,942 | 0,950 | 0,741 | 313 / 600 ms |
| vector | 50 | 0,779 | 0,596 | 0,863 | 0,933 | 0,958 | 0,734 | 351 / 739 ms |
| vector | 100 | 0,776 | 0,596 | 0,842 | 0,933 | 0,958 | 0,731 | 517 / 1 240 ms |
| hybrid | 50 | 0,785 | 0,604 | 0,875 | 0,933 | 0,950 | 0,742 | 350 / 738 ms |

(Hodnotitel chce na 20 jednotek 40 chunků, proto nejmenší počet kandidátů je 40.)

- **Přínos je malý:** +0,02 až +0,03 nDCG@10, tedy 3 až 4 %. Nejvíc získají hesla (0,69 → 0,79), parafráze (0,41 → 0,47) a dotazy bez diakritiky (0,82 → 0,88); dotazy napříč akty ztratí (1,00 → 0,94). Na 120 dotazech je to rozdíl několika dotazů. Víc kandidátů nepomáhá, reranker pak víc chybuje.
- **Cena je vysoká:** další model (2,3 GB), na GPU třetina sekundy na dotaz (vektorové hledání trvá 11 ms) a na CPU (16 vláken) asi 17 s na dotaz při 50 kandidátech, což pro server nepřipadá v úvahu. Kontejner (fáze 7) počítá s torch jen pro CPU.
- **Rozhodnuto 13. 12. 2026: reranker se nezavádí.** Vrátit se k němu, pokud server poběží na GPU, nebo s větší sadou dotazů, na které by přínos šel prokázat.

## Kontejner

Zavedeno 8. 12. 2026 (fáze 7). Image nese kód a model, databáze a pracovní adresář aktualizace leží ve volume `/data` (v `compose.yaml` adresář `${LAW_DATA:-./data}` hostitele).

```bash
docker build -t legal-mcp:cpu .                                  # server a měsíční aktualizace
docker build --build-arg TORCH_VARIANT=cuda -t legal-mcp:cuda .  # prvotní naplnění na GPU
docker compose --profile gpu run --rm index-gpu    # prvotní naplnění (law_update.py --device cuda)
docker compose up -d law                           # server na http://localhost:8765/mcp
docker compose --profile update run --rm update    # měsíční aktualizace na CPU
```

- **Dvě varianty z jednoho Dockerfile.** `TORCH_VARIANT` vybírá extra `cpu` (torch `+cpu` z indexu PyTorch, bez knihoven CUDA) nebo `cuda` (torch z PyPI). Extras jsou v `pyproject.toml` deklarované jako konfliktní, takže lock drží obě varianty s hashi a bez nich přichází torch z PyPI jako dřív. Jediné extra `cpu` bez konfliktu nestačilo: uv pak bral torch z CPU indexu i pro vývoj na GPU. Index celé Sbírky se staví na GPU (asi 52 minut proti 17–21 hodinám na CPU), server a měsíční přírůstky běží na CPU. Manifest zařízení nenese, takže databázi postavenou variantou `cuda` (nebo přes uv na hostiteli) čte server z varianty `cpu` beze změny.
- **Model v image.** Stage `model` spustí `fetch_model.py`, který připojí výchozí model stejně jako indexer (ve změřené revizi), takže v cache (`SENTENCE_TRANSFORMERS_HOME=/opt/models`) je přesně commit z manifestu. Image běží s `HF_HUB_OFFLINE=1`; server ani aktualizace model nestahují.
- **Server** běží jako uživatel `law` s `--transport streamable-http --host 0.0.0.0 --port 8765`. `compose.yaml` váže port jen na `127.0.0.1`. Ochrana proti DNS rebinding přijímá hlavičky Host `localhost`, `127.0.0.1` a `[::1]`; jiné jméno (jiný kontejner, počítač v síti) povolí `--allowed-host`. Server se v Claude Code registruje adresou: `claude mcp add --transport http law http://localhost:8765/mcp`.
- **Aktualizace za běhu serveru.** Server čte tabulku se silnou konzistencí (`read_consistency_interval` 0), takže měsíční aktualizaci z jiného kontejneru vidí bez restartu. Bez toho by zůstal u verze tabulky z otevření a úklid verzí po běhu indexeru by mu smazal soubory. Restart je potřeba po `--recreate` nebo změně modelu, protože manifest server čte jednou. Během přepisu znění jsou jeho řádky chvíli smazané (přepis není transakce, viz Aktualizace).
- **`law_update.py`** stáhne dumpy 001, 002, 003, 004, 007 a 008 jen tehdy, když se od minula změnily (`If-Modified-Since`), a každý nejdřív do `<název>.part`, takže přerušené stažení dosavadní dump nepoškodí. Pak spustí `esbirka_load.py import`, `chunk` a `acts`, `eurlex_load.py` nad seznamem aktů EU (`--eurlex-acts`, výchozí `eurlex_acts.toml`, který je i v image) do `<work>/eurlex` a jeden běh indexeru se soubory chunků obou zdrojů a s katalogem znění a katalogem aktů každého z nich, takže zhutnění a stavba indexů proběhnou jednou. Chyba Cellaru nebo stahování Formexu zastaví aktualizaci dřív, než začne indexer. `--no-eurlex` krok EU vynechá a indexeru nepředá katalogy EU, takže znění EU v databázi zůstanou, jak jsou; `--no-download` se týká jen dumpů, na Cellar se aktualizace ptá dál (balíky Formexu už v cache znovu nestahuje). Pracovní adresář (`--work`, v kontejneru `/data/esbirka`) drží dumpy, úložiště fragmentů, soubory chunků, katalogy a cache balíků Formexu mezi běhy.
- **CI** staví stage `build` varianty `cpu` (bez modelu), aby se Dockerfile nerozešel s `uv.lock`.

Ověřeno 8. 12. 2026 na RTX 4070 12 GB a Ryzenu 9 7950X3D:

| Image | Torch | Rozbalený | Komprimovaný | Z toho model | Prostředí (`/app/.venv`) |
|---|---|---|---|---|---|
| `legal-mcp:cpu` | `2.15.0+cpu` | 4,3 GB | 1,8 GB | 2,3 GB | 1,8 GB |
| `legal-mcp:cuda` | `2.15.0+cu132` | 8,4 GB | 4,5 GB | 2,3 GB | 6,1 GB |

- **Model bez sítě.** Varianta `cpu` s `--network none` zaindexovala Ústavu (115 chunků za 34 s) a vektor zkušebního textu je stejný jako s převedenými vahami. Revize `5617a9f6…` nese váhy jen jako `pytorch_model.bin`. Transformers po načtení stahoval na pozadí převedenou kopii `model.safetensors` z PR větve hubu (dalších 2,2 GB v image), proto stage `model` nastavuje `DISABLE_SAFETENSORS_CONVERSION=1`.
- **Prvotní naplnění celé Sbírky** (`docker compose --profile gpu run --rm index-gpu`, dumpy z noci 8. 12. 2026) trvalo 2 h 44 min: stažení 1,9 GB dumpů 3 min, import 5 min, chunk a katalogy 1 min, indexování 2 h 33 min, zhutnění a indexy 2 min. Výsledek: 8 494 znění v rozsahu, 1 132 přeskočených (bez textu nebo bez jednotek), 7 362 souborů chunků (883 MB) se 180 414 chunky v 7 092 aktech; 145 991 vektorů spočítaných, 34 057 převzatých (stejný text v budoucích zněních), žádný chunk zkrácený na kontext. Katalog nese 46 134 aktů a 38 160 novel. GPU bylo celou dobu vytížené na 100 % a embedovalo asi 16 textů za sekundu, ne 58 jako na korpusu v1: texty celé Sbírky jsou delší (smlouvy, přílohy s tabulkami). Odhad 52 minut z fáze 3 tedy neplatil.
- **Server nad celou Sbírkou** (varianta `cpu`, `docker compose up -d law`, klient MCP přes `http://localhost:8765/mcp`): `database_info` 0,07 s, `find_act` podle slov 0,9 s, `get_provision` 0,06 s, `act_structure` 0,03 s, `changes_since` 0,2 s, první `search_law` 5,8 s (načtení modelu), další 0,1 s. Proces zabírá 3 GB paměti. Hlavička Host `law:8765` dostane 421, po `--allowed-host law:8765` projde, cizí jméno dál 421.
- **Měsíční aktualizace** (`docker compose --profile update run --rm update`, varianta `cpu`) nad stejnými dumpy za běhu serveru trvala 9 min: dumpy se znovu nestahovaly (304), všech 7 362 znění zůstalo beze změny a nepřepočítal se žádný vektor. Server pak odpovídal dál bez restartu.

Omezení:

- **Image se nezveřejňuje** a snímek databáze také ne (úkol na později).
- **Prvotní naplnění na GPU potřebuje NVIDIA Container Toolkit** a `--gpus` (v `compose.yaml` rezervace zařízení). Bez GPU zbývá varianta `cpu` a asi den indexování.
- **Staré verze tabulky se uklidí jen po běhu, který něco zapsal.** Databáze po prvotním naplnění měla 9,4 GB, z toho 6,5 GB manifesty 14 763 verzí tabulky (indexer zapisuje znění po jednom) a 1,3 GB datové soubory z doby před zhutněním. Indexer teď po zápisu smaže verze vystřídané před víc než 30 s (viz Aktualizace, Úklid verzí tabulky). Na kopii té databáze trval úklid 87 s a zmenšil ji na 1,5 GB (data 1,3 GB, indexy 231 MB, jedna verze); 5 724 vektorových dotazů, které souběžně běžely jako ze serveru, prošlo bez chyby (8. 12. 2026). Běh bez změn nemaže nic, takže databáze naplněná před touto změnou se zmenší až během, který něco zapíše.
- **Pracovní adresář zabírá místo:** dumpy asi 1,9 GB, úložiště fragmentů a soubory chunků další gigabajty. Dumpy se po běhu nemažou, aby příští běh mohl stáhnout jen změněné.

## EUR-Lex

- **Seznam aktů** je `eurlex_acts.toml` v repozitáři: čísla CELEX (`32014R0910`) v pořadí, v jakém se stahují. `eurlex_acts.read_act_list` odmítne (`ActListError`) prázdný seznam, číslo, které není CELEX nařízení, směrnice ani rozhodnutí (`3RRRR[RLD]NNNN`), a akt uvedený dvakrát. Akt vyřazený ze seznamu z databáze zmizí i se zněními při další aktualizaci (katalog EU ho už nevede); pojistka proti neúplnému katalogu platí i tady.
- **Identita** (`eurlex_model.py`): `act_id` je ELI díla bez `http://data.europa.eu/eli/` a `/oj` s předponou `eu/` (`eu/reg_impl/2015/1502`); jiné ELI (znění, jazyková verze, jiný zdroj) je `CellarError`. Rok a číslo aktu dává ELI, ne CELEX. Konsolidované znění je `<act_id>/<den účinnosti>`, text z Úředního věstníku `<act_id>/oj`.
- **Citace a název.** Názvy z Cellaru (`expression_title` výrazu v češtině) dělí slova i nezlomitelnými mezerami, proto se mezery sjednotí; poznámka „(Text s významem pro EHP)“ na konci názvu odpadne. Citace je druh aktu podle ELI (`KIND_NAMES`: `reg` nařízení, `reg_impl` prováděcí nařízení, `dir` směrnice…) a číslo aktu, jak ho uvádí název: první výskyt čísla, jehož dvě části jsou rok a číslo z ELI („nařízení (EU) č. 910/2014“, „nařízení (EU) 2016/679“, „směrnice 2002/58/ES“). Název bez takového čísla a druh mimo `KIND_NAMES` jsou `CellarError`. Citaci přečte týž parser citací jako u Sbírky, takže akt najde `910/2014`, `(EU) 2016/679` i celá citace.
- **Ověřeno na Cellaru 11. 12. 2026** pro akty seznamu, 2024/1183 a 2002/58/ES: každý má ELI díla a český název. Datum vstupu v platnost (`resource_legal_date_entry-into-force`) je vícehodnotové: eIDAS má dvě (17. 9. 2014 a 1. 7. 2016, den použitelnosti), AI Act pět (postupné použití od 1. 8. 2024 do 2. 8. 2027). Platnost textu z Úředního věstníku se proto počítá od nejstaršího z nich (krok `eurlex_versions`). Konec platnosti je u všech `9999-12-31`, tedy neurčený.
- **Katalog Cellaru** (`eurlex_catalog.CellarCatalog` nad `SparqlClient`) má čtyři dotazy, všechny ukotvené na přesné literály CELEX (`"32014R0910"^^xsd:string`; číslo s jinými znaky než `[0-9A-Z()-]` se do dotazu nedostane, `CellarError`). `acts(celexes)` popíše jedním dotazem (`VALUES`) všechny dané akty v daném pořadí jako `CellarAct` (CELEX, ELI díla, český název, nejstarší den vstupu v platnost, konec platnosti; `9999-12-31` je `None`); akt, který Cellar nezná nebo kterému chybí ELI, český název nebo den vstupu v platnost, je `CellarError`, a to pro celý dotaz. `consolidated_versions(celex)` vrátí konsolidovaná znění od nejstaršího jako `ConsolidatedVersion` (CELEX znění, den začátku a vše, co znění zapracovává, jako `ConsolidatedResource` s CELEX a ELI). `application_days(celexes)` a `corrections(celexes)` viz Opravy a použitelnost.
- **Konsolidovaná znění v Cellaru (11. 12. 2026).** Znění se vážou na dílo přes `act_consolidated_based_on_resource_legal`; vedle nich tam visí i zdroje bez CELEX (u eIDAS 20 dalších), které znění nejsou, proto dotaz CELEX znění vyžaduje. Seznam toho, co znění zapracovává, obsahuje akt sám, jeho opravy (`32014R0910R(01)` s ELI `…/corrigendum/2014-11-12/oj`), novely, které znění zapracovalo poprvé (eIDAS: 2024/1183 ve znění 2024-05-20, NIS2 ve znění 2024-10-18), a někdy i předchozí konsolidované znění (ELI s datem); seznam tedy není kumulativní. Novelu proto datuje první znění, které ji vede, a za novelu se počítá jen zdroj s ELI díla jiného aktu. První konsolidované znění začíná dnem vyhlášení, ne vstupem v platnost (NIS2: znění 2022-12-27, v platnost 2023-01-16). Počty znění: eIDAS 3, AI Act 2 (2024-07-12 a 2026-07-27 s novelou 32026R1744), prováděcí nařízení 2015/1502 2 (novela 32022R0960), GDPR, DSA a NIS2 po jednom.
- **Znění a jejich platnost** (`eurlex_versions.py`, čisté funkce). `act_versions` dá aktu text z Úředního věstníku (`…/oj`, vyhlášené znění, platí od nejstaršího dne vstupu v platnost do konce platnosti aktu, IRI je ELI díla) a konsolidovaná znění s platností: každé končí den před začátkem dalšího, poslední koncem platnosti aktu; IRI znění je dokument Cellaru `http://publications.europa.eu/resource/celex/<CELEX znění>`. Začátek konsolidovaného znění je den, který vede Cellar, i když předchází vstupu v platnost (první znění NIS2 začíná dnem vyhlášení 27. 12. 2022, směrnice vstoupila v platnost 16. 1. 2023): identifikátor znění tak odpovídá ELI znění a rozdíl je jen pár dní u prvního znění. `versions_in_scope` vybere znění účinné ke dni (konsolidované; text z Úředního věstníku jen tehdy, když žádné konsolidované účinné není, tedy u aktu bez nich i dřív, než první začne) a všechna pozdější konsolidovaná; akt, který už neplatí, nemá v rozsahu nic. `version_catalog` vede všechna znění všech aktů seznamu, i text z Úředního věstníku vedle konsolidovaných.
- **Novely** (`amendments_of`). Novelou je zdroj s ELI díla jiného aktu, který konsolidované znění zapracovává; platí ode dne prvního znění, které ho vede (eIDAS: 2024/1183 od 20. 5. 2024, NIS2 od 18. 10. 2024). Opravy (ELI `…/corrigendum/…`), předchozí znění (ELI s datem) a zdroje bez ELI se vynechají a vrátí se jejich CELEX (u eIDAS 21: 13 oprav nařízení, 7 oprav novely 2024/1183 a znění 2024-05-20). Vazba aktu na sebe se vynechá mlčky. `act_catalog` složí katalog aktů EU: akty seznamu a jejich novely, každý akt jednou (NIS2 je v seznamu i novelou eIDAS), s novelami.
- **Stahování textů** (`eurlex_download.FormexDownloader`). Balík Formexu 4 se žádá `GET https://publications.europa.eu/resource/celex/<CELEX>` s `Accept: application/zip;mtype=fmx4` a `Accept-Language: ces`; Cellar odpoví 303 na zip v úložišti (`…/resource/cellar/<id>/zip`, po HTTP), `urllib` přesměrování sleduje. Ověřeno 11. 12. 2026: text eIDAS z Úředního věstníku je zip 42 kB (deskriptor `.doc.xml`, hlavní soubor a čtyři přílohy v samostatných souborech), konsolidované znění 2024-10-18 51 kB (deskriptor a jeden soubor). Balík nemá `Content-Length`, proto limit velikosti (`MAX_PACKAGE_BYTES`, 50 MB) hlídá `http_download.save_response(…, max_bytes)` během čtení. Dokument bez českého Formexu (text směrnice 2002/58/ES z Úředního věstníku; její konsolidované znění 02002L0058-20091219 český Formex má) i neznámé CELEX jsou 404, dokument bez českého jazykového znění 406 (konsolidované znění NIS2 02022L2555-20221227, ověřeno 12. 12. 2026); obojí je `FormexUnavailableError`, kterou načítání ohlásí a znění přeskočí; jiný stav, nedostupný server, neúplný nebo příliš velký balík jsou `DownloadError`. Balík se ukládá do cache `<CELEX>.zip` a znovu se nestahuje: dokument s daným CELEX (text v Úředním věstníku, konsolidované znění k jednomu dni) se nemění. CELEX se před použitím ověří (`eurlex_model.require_celex`), protože je i jménem souboru. Pauzu mezi požadavky přidává `http_download.PacedOpener` kolem openeru (před prvním požadavkem ne); kolik, určí kompoziční kořen načítání.
- **Text z Formexu** (`eurlex_formex`, `formex_markup`). `read_package` čte balík v paměti, bez rozbalování na disk: soubory dokumentu v pořadí `REF.PHYS` v části `FMX` deskriptoru (`….doc.xml`, u novějších aktů `….doc.fmx.xml`; zip je má v jiném pořadí a AI Act nese navíc obsah `….toc.fmx.xml`). `parse_text` rozumí kořenům `ACT` (text v Úředním věstníku), `ANNEX` (jeho příloha v samostatném souboru) a `CONS.ACT` (konsolidované znění s přílohami `CONS.ANNEX` v sobě); jiný kořen, balík bez deskriptoru, chybějící soubor a neplatné XML jsou `FormexError`. Jednotky jsou články (`ARTICLE` v `ENACTING.TERMS` a jeho `DIVISION`, číslo z `TI.ART`, nadpis `STI.ART`), přílohy (číslo z `PŘÍLOHA I`, příloha bez čísla podle pořadí, nadpis ze `STI` nebo z dalších řádků `TI`) a zvlášť body odůvodnění (`CONSID` v `PREAMBLE`, číslo z `(12)`). `VISA`, `FINAL`, `BIB.INSTANCE` a seznam novel `FAM.COMP` se nečtou. Formex prvky členění neidentifikuje, cesta `Division` je proto jejich pořadí (`/div_2/div_1`), jedinečná ve znění. Řádky textu: blok (`ALINEA`, `P`, `TXT`…) je řádek, číslo `NO.PARAG`/`NO.P` začíná řádek po něm, položka pomlčkového seznamu dostane `—` (Formex pomlčku nenese), hloubku zvyšují `PARAG`, `ITEM`, `GR.SEQ` a `QUOT.S` (citovaný text novely). Poznámka pod čarou je v textu ` 1)`, značka je číslo z `NOTE.ID` (`E0012` → `12`) nebo vlastní značka citovaného předpisu (`NUMBER.ORG`, `*`); poznámky tabulky stojí v `GR.NOTES` a buňky na ně odkazují `NOTE.REF`. Tabulka je jeden uzel s řádkem `buňka | buňka` na řádek tabulky a řádky `TYPE="HEADER"` jako záhlaví, které dělení opakuje; buňka sloučená přes řádky (`ROWSPAN`) v dalších řádcích chybí, takže ty mají méně buněk. Ověřeno 12. 12. 2026 na balících eIDAS (text i konsolidované znění 2024-10-18), GDPR, NIS2, AI Act a 2015/1502: GDPR 99 článků a 173 bodů odůvodnění, eIDAS v Úředním věstníku 52 článků, 4 přílohy a 77 bodů, konsolidované eIDAS 85 článků a 7 příloh, AI Act 113 článků, 13 příloh a 180 bodů, NIS2 46 článků, 3 přílohy a 144 bodů; žádná jednotka bez textu. Nejdelší jsou definice (čl. 3 AI Actu 15 779 znaků) a tabulka přílohy 2015/1502 (24 696 znaků), ty se při chunkování dělí.
- **Chunky EU** (`chunker_eurlex`). Znění dostane body odůvodnění z textu v Úředním věstníku a za nimi své články a přílohy. ID chunku je znění a pododdíl, jak ho jmenuje EUR-Lex (`eu/reg/2014/910/2024-10-18/art_5a`, `…/anx_II`, `…/rct_12`, část `#k`), označení `Čl. 5a`, `Příloha II`, `bod 12 odůvodnění`. Pole `eli` je ELI znění, ve kterém text vyšel: konsolidované znění `http://data.europa.eu/eli/reg/2014/910/2024-10-18`, bod odůvodnění vždy text v Úředním věstníku (`…/oj`). Embed text nenese nic ze znění, takže bod odůvodnění má ve všech zněních stejný otisk a vektor se počítá jednou. Poznámka pod čarou je v seznamu `1) text`. Ověřeno 12. 12. 2026 na stejných balících: konsolidované eIDAS 172 chunků (77 bodů, 85 článků, 7 příloh; dělí se čl. 3, 5a a 24), GDPR 272, NIS2 195, AI Act 309, 2015/1502 18 (tabulka přílohy na 4 části, záhlaví v každé); žádná část nepřesahuje limit, delší embed text (nejvýš 11 353 znaků, příloha I NIS2 s 23 poznámkami) dávají jen připojené poznámky, které se do limitu nepočítají.
- **Naplnění** (`eurlex_load`). Nejdřív metadata všech aktů seznamu jedním dotazem, konsolidovaná znění každého aktu a popis novel, které v seznamu nejsou; chyba kteréhokoli aktu zastaví příkaz dřív, než se cokoli stáhne nebo zapíše. Pak balíky Formexu: text v Úředním věstníku každého aktu (body odůvodnění) a text každého znění v rozsahu, každý balík aktu jednou. Znění bez českého Formexu (404, 406), s balíkem, kterému parser nerozumí, bez článků a příloh nebo se dvěma jednotkami jednoho ID se přeskočí a vypíše s důvodem; akt bez českého textu v Úředním věstníku má znění bez bodů odůvodnění. Chyba stahování zastaví příkaz před zápisem katalogů. **Náhrada textem v Úředním věstníku** (rozhodnuto 12. 12. 2026): konsolidované znění v rozsahu, které Cellar česky nemá (404, 406) a které nezapracovává žádnou novelu (jen akt sám a jeho opravy, `eurlex_versions.consolidates_amendment`), nahradí text v Úředním věstníku; ten se zapíše jednou, i když nahrazuje víc znění, a výpis náhradu jmenuje. Jeho text je až na opravy týž. Znění, které novelu zapracovává, se dál přeskočí, protože starší text by byl zavádějící; nenahrazuje se ani znění s balíkem, kterému parser nerozumí. Server pak k jeho dnům čte text v Úředním věstníku, protože konsolidované znění v databázi není. Ověřeno 12. 12. 2026 na živém Cellaru se seznamem šesti aktů: 6 souborů chunků, 1 224 chunků (eIDAS 2024-10-18 172, 2015/1502 2022-07-11 18, GDPR 2016-05-04 272, DSA v Úředním věstníku 250 s 93 články a 156 body, NIS2 v Úředním věstníku 195, AI Act 2026-07-27 317), žádné přeskočené znění; DSA a NIS2 nahrazují jediné konsolidované znění (02022R2065-20221027, 02022L2555-20221227), které Cellar česky nemá. Katalog 16 znění, katalog 9 aktů se 4 novelami (2024/1183 a NIS2 u eIDAS, 2022/960 u 2015/1502, 2026/1744 u AI Actu). Opakovaný běh za 3 s nic nestáhl a dal bajtově stejné soubory. Cellar vede u DSA dva dny vstupu v platnost, 2022-11-16 a 2022-02-17 (před datem dokumentu 2022-10-19, zřejmě místo dne použitelnosti 2024-02-17). `CellarCatalog` proto bere nejdřívější den vstupu v platnost, který není dřív než datum dokumentu (`cdm:work_date_document`), a akt bez takového dne odmítne; text DSA v Úředním věstníku platí od 2022-11-16 (ověřeno 12. 12. 2026 na živém Cellaru, ostatní akty seznamu beze změny).
- **Opravy a použitelnost** (krok 10.7, rozhodnuto 15. 12. 2026, otevřené otázky 9 a 10).
  - **Opravy.** `CellarCatalog.corrections(celexes)` vrátí opravy (`cdm:resource_legal_corrects_resource_legal`), které mají českou jazykovou verzi, jako `CellarCorrection`: CELEX opraveného aktu a opravy, ELI opravy (bez něj dokument Cellaru podle CELEX) a datum dokumentu. Opravy jiných jazyků se nečtou, protože český text nemění.
  - **Dny použitelnosti.** `application_days(celexes)` čte poznámky Cellaru ke dnům `resource_legal_date_entry-into-force` a `directive_date_transposition` (`owl:Axiom` s `annotation:type_of_date` a `annotation:comment_on_date`). Den typu `MA` je použitelnost celého aktu, s kódem `MA/PART` jeho části. U směrnice je `ADOPTION` lhůta k přijetí předpisů k provedení a `APPLICATION` den, od kterého je státy použijí. Den vstupu v platnost (`EV`) se nebere. Kódy `{ART|…} 113(a)` dávají ustanovení „čl. 113 písm. a)“ (`52.2` je „čl. 52 odst. 2“). Den před datem dokumentu se vynechá jako chyba dat (DSA 2022-02-17).
  - **Cesta do databáze.** `eurlex_load` převede obojí na `Correction` a `ApplicationDay` aktů seznamu a zapíše je do katalogu aktů (`acts.json`, formát 4). Indexer je uloží do tabulek `act_correction` a `application_day` (revize metadat 4) a nahrazuje je po zdrojích jako novely. Katalog e-Sbírky je má prázdné.
  - **Server.** `get_provision` a `act_structure` uvedou u aktu s dny použitelnosti řádek „Použitelnost: …“ před upozorněním zdroje. Text z Úředního věstníku (vyhlášené znění) upozorní na české opravy, které nemá; konsolidované znění je zapracovává zpětně. `changes_since` vypíše české opravy vyhlášené po počátečním a nejpozději konečným dnem. Instrukce serveru říkají, že u předpisu EU vstup v platnost není den, od kterého se použije.
  - **Ověřeno 15. 12. 2026.** Živý Cellar dal pro šest aktů seznamu 4 opravy a 10 dnů použitelnosti (`eurlex_load`: katalog 9 aktů, 4 novely; chunky beze změny, 1 224). Nad kopií `metadata.sqlite` databáze celé Sbírky proběhla migrace z revize 3 na 4 a server vrací:
    - u AI Actu čtyři dny (2. 2. 2025 a 2. 8. 2025 části, 2. 8. 2026 celý akt, 2. 8. 2027 část);
    - u NIS2 lhůty provedení (17. 10. 2024 a 18. 10. 2024);
    - u GDPR 25. 5. 2018;
    - v `changes_since` GDPR za rok 2021 opravu z 4. 3. 2021.
  - **Opravy v textu.** Žádné znění v databázi dnes opravu nepostrádá: DSA a NIS2, jediné akty čtené z Úředního věstníku, českou opravu nemají.
  - **DSA.** Kvůli chybě dat Cellaru zůstane u DSA jen použitelnost části od 16. 11. 2022. Den 17. 2. 2024 Cellar nevede.
- **Ověření 12. 12. 2026** (krok 18 plánu fáze 9; model `bge-m3` v obrazu `cuda` na RTX 4070).
  - *Naplnění z živého Cellaru* do prázdného pracovního adresáře trvalo 17 s: 10 balíků Formexu (0,8 MB), 6 souborů chunků, 1 224 chunků, katalog 16 znění a 9 aktů se 4 novelami; DSA a NIS2 nahradil text v Úředním věstníku. Jednotky odpovídají textům: GDPR 99 článků a 173 bodů odůvodnění, DSA 93 a 156, NIS2 46 článků, 144 bodů a 3 přílohy, eIDAS 85 článků (s články novel 2024/1183 a NIS2), 7 příloh a 77 bodů (souvisle 1–77), AI Act 2026-07-27 119 článků, 14 příloh a 180 bodů, 2015/1502 2 články, 1 příloha a 12 bodů. Rozdělených jednotek je 10; nejdelší embed text (příloha I NIS2, 11 353 znaků) přesahuje limit jen 23 poznámkami pod čarou.
  - *Dočasná databáze* z pěti znění Sbírky (OZ 2026 a 2027, 297/2016, 110/2019, 264/2025) a šesti znění EU s katalogy obou zdrojů: 4 515 vektorů spočítaných a 3 089 převzatých za 2 min. Běh jen se soubory a katalogy e-Sbírky nechal znění EU, katalog EU (9 aktů) i jeho 4 novely beze změny. Opakovaný `eurlex_load` za 3,5 s nic nestáhl (balíky i soubory bajtově stejné) a indexer nespočítal žádný vektor.
  - *Nástroje serveru přes stdio* (klient MCP): `database_info` ukazuje data obou zdrojů; `find_act` najde eIDAS podle `910/2014`, GDPR podle zkratky i podle `32016R0679` a 2024/1183 vypíše jako akt mimo databázi; `get_provision` vrátí čl. 3 GDPR, přílohu I eIDAS i bod 12 odůvodnění GDPR (s ELI textu v Úředním věstníku), `act_structure` kapitoly a oddíly eIDAS, `changes_since` u eIDAS znění 2024-10-18 s novelou NIS2, `get_provision` pro 2024/1183 nabídne měněný eIDAS. DSA k 1. 12. 2022 vrátí text v Úředním věstníku, k 1. 6. 2022 nic (platí od 16. 11. 2022). Text EU končí upozorněním zdroje; hledání („pověřenec pro ochranu osobních údajů“, „hlášení kybernetického bezpečnostního incidentu“) míchá výsledky obou zdrojů a upozornění uvede jednou.
  - *`law_update` nad kopií databáze celé Sbírky* (dumpy z 8. 12. 2026, `--no-download --device cuda`, bez `--recreate`) trval 13 min 26 s a skončil stavem 0: 6 nových znění EU s 1 224 vektory, všech 7 362 znění Sbírky beze změny (refaktoringy fáze 9 nezměnily žádný chunk Sbírky), nic staženo; katalog má 46 134 aktů e-Sbírky a 9 aktů EU, novel 38 164. Úklid verzí zmenšil databázi z 9,3 GB na 3,2 GB. Server nad ní: `find_act` 0,8–0,9 s, `get_provision` 0,03–0,07 s, první `search_law` 5,7 s (načtení modelu), další 0,07 s. Na „pověřenec pro ochranu osobních údajů“ vede pět paragrafů zákonů Sbírky před články 38 a 39 GDPR, na „kvalifikovaný elektronický podpis“ eIDAS před § 14 zákona 281/2021.
  - Den dat e-Sbírky ukazuje `database_info` 12. 12. 2026, ačkoli dumpy jsou z 8. 12.: den stažení je den kroku `chunk` (viz Výsledky průzkumu dumpů, Omezení).

## Otevřené otázky

1. **Historie znění:** server od fáze 6 odpovídá k zadanému dni nad zněními, která databáze má (viz Server). Rozhodnuto 13. 12. 2026 dotáhnout i znění starší než první naplnění, a podle měření od 1. 1. 2020 bez zrušených aktů, s nastavitelným začátkem a zrušenými akty (viz Historie znění).
2. **Embedding model:** rozhodnuto 2. 12. 2026: `BAAI/bge-m3` přes sentence-transformers (viz Rozhodnutí o modelu). Změna modelu znamená přepočítat celý index.
3. **Ollama:** rozhodnuto 9. 12. 2026 s fází 8: zůstává volitelným backendem a do kontejneru se nepřibaluje. Výchozí je od 2. 12. 2026 embedding v procesu; databázi postavenou přes Ollamu kontejner obslouží jen s `OLLAMA_HOST` mířícím na Ollamu mimo něj. Backend drží uložené záznamy měření z Ollamy opakovatelné.
4. **Skupinové nadpisy:** heuristika (nadpis platí do dalšího nadpisu, do paragrafu s vlastním nadpisem nebo do konce nadřazeného prvku) sedí na Ústavě přesně: prezident Čl. 54–66, vláda Čl. 67–80, Ústavní soud Čl. 83–89, soudy Čl. 90–96. Otevřených zůstává 19 míst (13 v OZ, 6 v ZOK).
   - e-Sbírka v nich vede nadpis jako vlastní nadpis paragrafu, věcně se ale zřejmě vztahuje i na další paragrafy bez nadpisu (např. OZ „Sídlo“ nad § 136 a § 137, ZOK „Převod vlastnického práva“ nad § 25 a § 26).
   - **Rozhodnuto 29. 11. 2026: vlastní nadpis se přenáší.** Paragrafy bez nadpisu, které za ním následují, ho dostanou jako skupinový nadpis (`group_heading`), a to až do dalšího nadpisu nebo do konce nadřazeného prvku. Pole `heading` zůstává jen pro nadpis, který má paragraf v e-Sbírce.
   - Týká se to 363 paragrafů: 304 v OZ, 55 v ZOK, 2 v zákoně 300/2008, 1 v zákoně o DPH a 1 v zákoně 12/2020. V OZ a ZOK nadpis na vzorku sedí (např. „Základní ustanovení“ pachtu pro § 2332–2341). Umístění nadpisu pod označením paragrafu ani v docx tyto případy od vlastních nadpisů nerozliší.
   - Známé omyly: § 57 zákona o DPH (výchova a vzdělávání) dostane „Nájem nemovité věci“ z § 56a a § 9r zákona 12/2020 (přestupky) dostane „Prokazující“ z § 9q. Oba řeší opravy dat v `corrections/` (viz Opravy dat).
5. **Dlouhé paragrafy a přílohy:** rozhodnuto dělit po odstavcích, odstavec nad limit podle písmen a bodů. Limit je 8 000 znaků (`--max-chars`) a počítá se do něj záhlaví a text jednotky, ne poznámky pod čarou (tak i zůstane, rozhodnuto 13. 12. 2026). Pro zvolený `bge-m3` se měřily i nižší limity a rozdíl v kvalitě se nenašel, limit proto zůstává (rozhodnuto 2. 12. 2026, viz Limit `--max-chars`). Fragment nad limit (velká tabulka) se dělí po řádcích se zopakovaným záhlavím.
6. **Co se stávajícím `chunker.py`:** rozhodnuto 9. 12. 2026: odstraněn spolu se soubory docx a `docs/legal/chunked/` (fáze 8). Zůstává ve větvi `legacy`.
7. **Upřesnění rozsahu:** smíšené novely jsou v rozsahu, akty mimo typy právní předpis a mezinárodní akt (sdělení, nálezy ÚS, úplná znění) ne. **Rozhodnuto 13. 12. 2026: rozsah zůstává, jak je** (podle doporučení níže). Nálezy Ústavního soudu nemají paragrafy ani články, pro ně by byla potřeba jiná jednotka chunku.
   - Podklady z dumpu 001 z 11. 12. 2026 (ke 13. 12. 2026):
     - V rozsahu je 8 224 aktů s 8 505 zněními. Z nich 866 jsou smíšené novely (`SMISNOV`), ostatní `NOPRAKT`.
     - Mimo rozsah je 8 975 nezrušených aktů sbírek `sb` a `sm`, které nejsou čistými novelami: 5 304 oznámení, 1 596 sdělení, 605 nálezů ÚS, 386 úplných znění, 322 usnesení (`USNESENI`), 204 `UNBEZP`, 188 `OPATRENI`, 101 `UNOPATRENI`, 87 `UNZAKON`, 83 `ROZHPREZ` a dalších 99 v sedmi podtypech.
   - Doporučení: potvrdit rozsah, jak je.
     - Smíšená novela nese vedle novelizačních bodů i vlastní ustanovení (přechodná, účinnost), která hledání potřebuje.
     - Úplná znění dubluje konsolidace e-Sbírky.
     - Nálezy ÚS by potřebovaly vlastní jednotku chunku (body odůvodnění) a patří spíš k judikatuře než ke Sbírce předpisů.
8. **Akty bez jednotek:** 1 525 aktů v rozsahu (hlavně sdělení ke smlouvám a nestrukturované smlouvy) nemá paragraf, článek ani přílohu. Vynechat, nebo pro ně zavést jednotku „celý text“? **Rozhodnuto 13. 12. 2026: zavést jednotku „celý text“** (podle doporučení níže). Zavedeno 15. 12. 2026 v kroku 10.9 (viz Celý text a jednotky smluv).
   - Podklady z 13. 12. 2026 (dump 001 z 11. 12.):
     - 1 522 aktů v rozsahu nemá ve vybraném znění paragraf, článek ani přílohu:
       - 983 sdělení ke smlouvám (`MSOZNAMENI`), 482 smluv (`MSSMLOUVA`), 10 oprav smluv;
       - 39 vyhlášek, hlavně první republiky (změny úředních názvů obcí, vyhlášení účinnosti úmluv), 6 zákonů a 2 nařízení.
     - Krok `chunk` přeskočí 1 128 znění. Ostatní mají preambuli a chunky z ní (soubor chunků jen s preambulí má 688 znění).
     - Přeskočená znění jsou většinou krátká: medián 10 fragmentů, 90 % nejvýš 27. Přes 100 fragmentů má 19 z nich. Největší jsou sdělení o přílohách úmluv o přepravě nebezpečných věcí (159/1997 Sb., 29/1998 Sb., 65/2003 Sb. m. s.) s 8 700 až 11 500 fragmenty.
     - Patří k nim i zákony vyhlášené v listopadu a prosinci 2026, například 220/2026 Sb. o ekodesignu a 240/2026 Sb. (cizinecký zákon). Jejich znění má v dumpu jen čtyři fragmenty záhlaví, text e-Sbírka zatím nerozčlenila. U nich jde o dočasnou mezeru, kterou zaplní některá z dalších aktualizací.
   - Doporučení: zavést jednotku „celý text“ pro znění bez paragrafů, článků a příloh.
     - Text se složí z fragmentů jako preambule a dělí se po řádcích stejně jako dlouhá jednotka.
     - Přibude asi 1 100 znění, většinou s jedním chunkem. Několik velkých sdělení dá stovky až tisíce chunků.
     - Hlavní přínos jsou smlouvy a sdělení o jejich platnosti, na které se dnes nedá dotázat.
     - Nové zákony bez rozčleněného textu to nevyřeší; ty `find_act` pozná z katalogu.
9. **Opravy aktů EU (corrigenda):** Cellar je vede jako samostatné dokumenty (`…R(01)`) s ELI opravy (`…/eli/reg/2014/910/corrigendum/2014-11-12/oj`, ne ELI díla; ověřeno 11. 12. 2026) a konsolidovaná znění je uvádějí mezi tím, co zapracovávají. Fáze 9 je mezi novelami vynechá a spočítá. **Rozhodnuto 15. 12. 2026: ukazovat české opravy** (podle doporučení níže, krok 10.7; viz EUR-Lex, Opravy a použitelnost).
   - Podklady z živého Cellaru (15. 12. 2026, krok 10.7):
     - Šest aktů seznamu má 43 oprav: eIDAS 13, 2015/1502 2, GDPR 3, DSA 12, NIS2 9, AI Act 4. Oprava se týká jen jazykových verzí, které Cellar u ní vede (`cdm:expression_uses_language`).
     - Český text opravují jen čtyři: eIDAS `32014R0910R(01)` z 12. 11. 2014, GDPR `R(02)` z 23. 5. 2018 a `R(03)` z 4. 3. 2021 a AI Act `32024R1689R(03)` z 27. 3. 2026. Ostatní opravují jiné jazyky (DSA a NIS2 žádnou českou opravu nemají).
     - Konsolidované znění zapracuje opravu zpětně do znění, které opravuje, bez nového dne začátku: znění GDPR od 4. 5. 2016 uvádí opravu z roku 2021, znění AI Actu od 12. 7. 2024 opravu z 27. 3. 2026. Text konsolidovaných znění v databázi tedy české opravy už nese.
     - Opravu nenese jen text v Úředním věstníku. Ten databáze dnes čte u DSA a NIS2, které českou opravu nemají, takže dnes mezera v textu není. Vznikla by, kdyby Úřední věstník nahradil znění aktu s českou opravou.
   - Doporučení: brát jen opravy s českou jazykovou verzí. `changes_since` aktu EU uvede české opravy vyhlášené mezi dny jako opravy (citace a den v Úředním věstníku). Odpověď z textu v Úředním věstníku upozorní na českou opravu, kterou ten text nemá.
10. **Počátek platnosti textu z Úředního věstníku:** fáze 9 bere den vstupu v platnost. U aktů s odloženým použitím (AI Act) se vstup v platnost a použitelnost liší; který den má server brát za účinnost, bylo otevřené. Chybný den vstupu v platnost před datem dokumentu (DSA 2022-02-17) se vynechává (viz EUR-Lex, Naplnění). **Rozhodnuto 15. 12. 2026: text platí dál od vstupu v platnost a server uvádí dny použitelnosti** (podle doporučení níže, krok 10.7).
   - Podklady z živého Cellaru (15. 12. 2026, krok 10.7):
     - Cellar vede u každého dne `resource_legal_date_entry-into-force` poznámku (`owl:Axiom` s `annotation:type_of_date` a `annotation:comment_on_date`).
     - Typ `EV` je vstup v platnost. Typ `MA` je den použitelnosti s článkem, který ho stanoví. `MA/PART` znamená použitelnost části aktu.
     - Dny podle aktů:
       - eIDAS: EV 17. 9. 2014, MA části 17. 9. 2014 a 1. 7. 2016 (čl. 52 odst. 2).
       - 2015/1502: jen EV 29. 9. 2015.
       - GDPR: EV 24. 5. 2016, MA 25. 5. 2018 (čl. 99).
       - DSA: EV 16. 11. 2022, MA části 16. 11. 2022. MA 17. 2. 2022 (čl. 93 odst. 2) je chyba za 17. 2. 2024. Jde o týž chybný den, který fáze 9 vynechává.
       - NIS2: EV 16. 1. 2023. Směrnice nemá MA, místo něj `directive_date_transposition`: přijetí předpisů do 17. 10. 2024 a jejich použití od 18. 10. 2024 (čl. 41 odst. 1).
       - AI Act: EV 1. 8. 2024, MA 2. 2. 2025 (čl. 113 písm. a), 2. 8. 2025 (písm. b), 2. 8. 2026 (čl. 113) a 2. 8. 2027 (písm. c).
     - Typ `EV` dává u všech šesti aktů tentýž den jako heuristika „nejdřívější den od data dokumentu“ (`eurlex_catalog._entry_into_force`). Heuristika proto zůstává.
   - Doporučení: platnost textu dál od vstupu v platnost. Použitelnost má u AI Actu čtyři dny a jediný den by text před ním skryl. Dny použitelnosti (MA, u směrnice provedení) s článkem uložit do katalogu aktů a server je uvede u aktu EU. MA před datem dokumentu vynechat jako chybu dat.
11. **Vyřazení aktu ze seznamu EU** stáhne jeho znění z databáze. Pojistka proti neúplnému katalogu (`ImplausibleCatalogError`, `--allow-withdrawals`) platí i pro EU; jestli má vyřazený akt zůstat jako historie, není rozhodnuté.
12. **Text mimo jednotky** (podklady 17. 12. 2026, viz Text mimo jednotky): 7,2 % znaků znění s jednotkami neleží v žádném chunku. Které skupiny indexovat? **Rozhodnuto 18. 12. 2026: jen (a), číslované body** (zavedeno v kroku 10.10, viz Body kapitol).
    - **(a) Číslované body textů bez článků:**
      - Bod pod kapitolou, jehož text začíná číslem s tečkami („1.1.3 Vynětí z platnosti“), se stane jednotkou „bod 1.1.3“. Vnořené body („1.1.3.6“) jsou jeho text. Breadcrumb tvoří část a kapitola.
      - Pokryje přílohy ADR, RID, ADN a řádů COTIF: 53 mil. znaků, odhadem do 20 tis. chunků, desítky minut na GPU.
      - Všechna vydání těchto přepravních řádů jsou samostatné akty bez konce účinnosti, takže hledání vrátí i starší vydání. To platí už dnes pro jejich úvodní články.
    - **(b) Úvodní text sdělení:** odstavce části `norma` mimo jednotky jako jednotka „úvod“ (1,7 mil. znaků ve 3 069 aktech). Nese den podpisu a vstupu smlouvy v platnost.
    - **(c) Zbytek textu v přílohách:** text bloku přílohy nebo smlouvy v příloze mimo jeho jednotky jako jedna jednotka bloku dělená na části (6,2 mil. znaků; hlavně akt o přistoupení k EU a závěrečné protokoly smluv).
    - **Doporučení:** (a) a (b). U (c) jde o text vedle článků bez vlastního členění a jednotka bloku by se pojmenovávala uměle.
    - Poznámky pod čarou bez odkazu, záhlaví a podpisy zůstanou mimo jednotky.

## Úkoly

Pořadí odpovídá závislostem. Každý úkol se řeší podle pravidel v `CLAUDE.md`.

### 0. Základ pro TDD

- [x] Přidat `pytest` jako vývojovou závislost a založit `tests/`.
- [x] Rozhodnout cílovou verzi Pythonu podle dostupnosti závislostí pro embedding: zůstává 3.14.
- [x] Charakterizační testy pro `chunker_esbirka.py` nad malými nahranými odpověďmi SPARQL.
- [x] Charakterizační testy pro `tools/compare_chunks.py`.
- [x] Charakterizační testy pro `indexer.py` a `mcp_law_server.py` před jejich úpravami (`tests/test_indexer.py`, `tests/test_mcp_law_server.py`). Model v nich nahrazuje deterministický `FakeEncoder` (do fáze 3 `FakeEmbeddings`) a LanceDB je skutečná v `tmp_path`. Vedle vad, na které odkazují úkoly níže, zachycují `known_defect` testy i drobnosti indexeru: chunk bez `char_count` skončí `KeyError` a `--dry-run` nad prázdným vstupem `ZeroDivisionError`.
- [x] Vyřešit adresář `.cluade/`: smazán. Byl to překlep za `.claude/` a agent v něm patřil jinému projektu (Django), pravidla kvality jsou v `CLAUDE.md`.

### 1. Chunker e-Sbírky

- [x] Oddělit SPARQL klienta od skládání chunků za abstrakci: `SparqlClient` v `esbirka_sparql.py` (od fáze 9 `sparql_client.py`), dotazy v `EsbirkaCatalog` (`esbirka_catalog.py`). Testy dostávají `FakeSparqlClient`, jen testy `HttpSparqlClient` nahrazují `urlopen`.
- [x] Opravit výběr znění: vyhlášené znění se použije, jen když žádné konsolidované není účinné (smlouvy mají jen vyhlášené).
- [x] Podpora aktů členěných na články (Ústava, mezinárodní smlouvy). U smlouvy je hierarchií její název.
- [x] Zpracování příloh (tabulky zploštěné na řádky „buňka | buňka“), preambulí a poznámek pod čarou. Poznámky jsou připojené k chunku, který na ně odkazuje (`footnotes`, na konci embed textu).
- [x] Dělení dlouhých jednotek po odstavcích (`esbirka_splitting.py`, od fáze 9 `unit_splitting.py`; `--max-chars`). Části mají `part`/`part_count` a ID `…#k`.
- [x] Ověřit pravidlo pro dosah skupinového nadpisu: viz otevřená otázka 4.
- [x] Ověřit chunker na předpisech z `docs/legal/chunked/`, Ústavě, smlouvě, zákoně o DPH, vyhlášce 259/2012 a NV 361/2007: viz výsledky výše. Oprava nalezená na NV 361/2007: název přílohy se bere přímo pod hlavičkou.
- [x] Dělit velké tabulky po řádcích: fragment nad limit se dělí po řádcích, záhlaví tabulky se opakuje v každé části.
- [x] Rozhodnout přenos vlastního nadpisu paragrafu na následující paragrafy bez nadpisu: přenáší se jako skupinový nadpis (otevřená otázka 4).
- [x] Odmítnout znění bez fragmentů. Když endpoint nevrátí žádný fragment nebo žádný fragment s textem, katalog vyhodí `EmptyVersionError` a chunker skončí chybou dřív, než cokoli zapíše, takže dosavadní výstup zůstane. Stejně skončí, když z fragmentů nevznikne žádný chunk (zjištěno 30. 11. 2026, viz Neověřeno).
- [x] Opravy dat mimo kód: soubory `corrections/<akt>.toml` s pojistkou proti zastarání (`esbirka_corrections.py`), dva známé omyly přenosu nadpisu opravené.

### 2. Datový model

Popis výsledku je v oddílu Datový model.

- [x] Navrhnout schéma metadat: akt, znění, chunk s ELI a platností od/do (`law_model.py`, `metadata_store.py`, schéma 2 tabulky `law_chunks`).
- [x] Identita chunku nezávislá na souboru a prefixu: znění a cesta uzlu. Soubory ve starém formátu indexer odmítá, takže ke kolizi `id` s chunky z docx nedojde.
- [x] Přeskakování vázat na akt, ne jen na číslo: `--skip AKT:JEDNOTKA:ČÍSLO`.
- [x] Manifest databáze: model, dimenze a verze schématu v `metadata.sqlite`, datum dat se odvozuje ze znění.
- [x] Schéma připravit na jiný zdroj než e-Sbírku (EUR-Lex: CELEX, články). Připravené jsou tabulky a model, chunker pro EUR-Lex formát 2 zatím nepíše.

### 3. Embedding bez Ollamy

- [x] Sestavit sadu testovacích dotazů se známými správnými paragrafy: `evaluation/queries/v1.toml`, 120 dotazů (viz Vyhodnocení modelů).
- [x] Vyhodnocovací nástroj a zmrazený korpus: `tools/evaluate_embedding.py`, `evaluation/corpus/v1/`.
- [x] Změřit kandidáty, které má Ollama (`nomic-embed-text`, `bge-m3`, `qwen3-embedding:0.6b`, `embeddinggemma`), a uložit záznamy do `evaluation/results/` (viz Výsledky měření).
- [x] Změřit `multilingual-e5-large` a `-small`, `bge-m3` a `Qwen3-Embedding-0.6B` přes sentence-transformers. Tím je první kolo (výběr modelu) změřené; `embeddinggemma` a `nomic-embed-text` mají jen měření z Ollamy.
- [x] Zapsat rozhodnutí o finálním modelu s odkazem na uložené výsledky: `BAAI/bge-m3` (viz Rozhodnutí o modelu). Je výchozím modelem indexeru.
- [x] Přeměřit `qwen3-embedding:0.6b` přes Ollamu s plným kontextem (`num_ctx`): uzavřeno 13. 12. 2026 bez měření. Model je vybraný (`bge-m3`) a `Qwen3-Embedding-0.6B` je změřený s plným kontextem přes sentence-transformers (nDCG@10 0,569 proti 0,559 z Ollamy se 4 096 tokeny), přeměření by výběr nezměnilo. Ollama u `bge-m3` přijme nejvýš 2 048 tokenů i s `num_ctx` (ověřeno 2. 12. 2026, viz Vyhodnocení modelů).
- [x] Zavést abstrakci pro embedding: `embedding.py`, Ollama za ní, profil modelu v manifestu (viz Embedding).
- [x] Backend v procesu nad sentence-transformers: `embedding_sentence_transformers.py` (viz Embedding).
- [x] Druhé kolo pro `bge-m3`: dávkování podle délky textů (`embedding_batching.py`), backend v procesu nad ONNX (`embedding_onnx.py`) a jeho porovnání se sentence-transformers na CPU (viz Výsledky měření).
- [x] Odhadnout dobu prvotního indexování celé Sbírky. Rychlost `bge-m3` je změřená: 58 chunků za sekundu na GPU a 2,4 až 2,9 na CPU. Rozsah k 2. 12. 2026 dává 180 380 chunků (146 646 v účinných a 33 734 v budoucích zněních, viz Složení znění z dumpů), takže indexování potrvá asi 52 minut na GPU a 17 až 21 hodin na CPU; jen účinná znění 42 minut, resp. 14 až 17 hodin.
- [x] Rozhodnout běhové prostředí pro server a pro kontejner spolu s rozhodnutím o modelu: torch přes sentence-transformers pro indexování i server (viz Rozhodnutí o modelu).
- [x] Rozhodnout, jestli se knihovny výchozího backendu stanou povinnou závislostí: zůstávají extra `sentence-transformers` (rozhodnuto 8. 12. 2026 s kontejnerem). Torch jen pro CPU přináší extra `cpu`.
- [x] Nastavit `--max-chars` podle kontextu zvoleného modelu a rozhodnout, co s jednotkou, která se do něj nevejde: limit zůstává 8 000 znaků (viz Limit `--max-chars`). Embed text, který se do kontextu modelu nevejde, model zkrátí od konce a indexer vypíše `id` chunku, jako dosud; v korpusu takový chunk není.
- [x] Rozhodnout, jestli se do limitu mají počítat poznámky pod čarou: nemají, zůstávají nad limitem (rozhodnuto 13. 12. 2026, viz Limit `--max-chars`).

**Požadavky na výběr modelu** (zadáno 30. 11. 2026). Finální model se vybírá měřením a výběr musí jít zpětně doložit:

- **Stejné podmínky pro všechny kandidáty.** Každý model se vyhodnotí nad stejnými chunky a stejnou sadou dotazů, přesným hledáním bez ANN indexu.
- **Výsledky se ukládají pro každý model a jeho verzi zvlášť**, ve strojově čitelném tvaru v repozitáři. Nové měření starší výsledky nepřepisuje, aby šly modely i jejich verze porovnat později.
- **Záznam jednoho měření nese:**
  - model a jeho přesnou verzi (digest v Ollamě, revizi na Hugging Face),
  - běhové prostředí a jeho verzi (Ollama, sentence-transformers, ONNX),
  - dimenze, délku kontextu a použité prefixy pro dotaz a dokument,
  - limit `--max-chars` a počet chunků zkrácených na kontext modelu,
  - soubory chunků s datem dat a verzi sady dotazů,
  - metriky kvality a výsledek každého dotazu, aby šlo dohledat, kde se modely liší,
  - rychlost indexování a dotazu, hardware a datum měření.
- **Souhrn a rozhodnutí patří do tohoto dokumentu:** srovnávací tabulka modelů, zvolený model a důvod volby.

**Plán fáze 3** (schváleno 1. 12. 2026):

- **Korpus** je neměnný, v `evaluation/corpus/v1/`: osm předpisů z `docs/legal/chunked/` (adresář je od fáze 8 jen v historii gitu a ve větvi `legacy`), Ústava, zákon o DPH a NV 361/2007 při `--max-chars 8000`. Jiné dělení je nový korpus (`v2`).
- **Dotazy** jsou v `evaluation/queries/v1.toml`, asi 120. Správné jednotky se zapisují jako `AKT:JEDNOTKA:ČÍSLO`. Kategorie: laický popis, právní termín, parafráze bez shodných slov, krátké heslo, bez diakritiky, anglicky, rozlišení mezi předpisy, články a přílohy.
- **Metriky:** hlavní je nDCG@10, vedle ní Recall@1, @5, @10, @20 a MRR@10, celkově i po kategoriích. Hodnotí se jednotky, části téže jednotky se slučují. Hledá se přesným kosinem nad vektory v paměti.
- **Záznam měření:** `evaluation/results/<model>/<čas>__<backend>__<revize>.json`, zapisuje se jen jako nový soubor. Vedle údajů z požadavků nese licenci modelu a u každého dotazu prvních 20 výsledků, aby šlo skóre přepočítat bez nového embeddingu.
- **Kandidáti:** `nomic-embed-text` bez prefixů i s nimi, `bge-m3`, `multilingual-e5-large` a `-small`, `qwen3-embedding:0.6b`, `embeddinggemma`.
- **Dvě kola:** nejdřív výběr modelu (Ollama, kde model je, a sentence-transformers pro všechny), potom výběr běhového prostředí pro dva nejlepší (sentence-transformers proti ONNX na CPU). Druhé kolo se po prvním zúžilo na `bge-m3`, protože vede o 0,15 nDCG@10.
- **Ollama** zůstává volitelným backendem (po migraci ve fázi 8 natrvalo, viz otevřená otázka 3), výchozí bude embedding v procesu.
- **Pořadí:** abstrakce embeddingu (hotovo), vyhodnocovací nástroj s korpusem a dotazy (hotovo), backend nad sentence-transformers a první kolo měření (hotovo), druhé kolo s backendem nad ONNX pro `bge-m3` (hotovo), rozhodnutí s výchozím modelem, běhovým prostředím a `--max-chars` (hotovo 2. 12. 2026).

Zjištěno 30. 11. 2026 při zkušebním indexování OZ:

- `nomic-embed-text` má v Ollamě kontext 2 048 tokenů (požadavek na 8 192 Ollama sníží s varováním v logu) a delší text mlčky zkrátí.
- Český právní text mu vychází na 2,4 znaku na token, do kontextu se tedy vejde zhruba 4 900 znaků. Limit 8 000 znaků ani `MAX_EMBED_CHARS` v indexeru tomu neodpovídají.
- V OZ se to týká jen šesti částí § 3080, který se neindexuje. Nejdelší jiný chunk (§ 1820, 4 337 znaků) má 1 820 tokenů. U příloh s tabulkami (NV 361/2007, zákon o DPH) se zkrácení projeví.

### 4. Prvotní naplnění z dumpů

- [x] Ověřit skutečný tvar dumpů 001–004 na vzorku: viz výsledky průzkumu dumpů. Výřez dumpu 001 je v `tests/fixtures/dumps/`.
- [x] Proudové zpracování dumpů bez načtení celého souboru do paměti (`esbirka_dump.py`).
- [x] Výběr rozsahu: účinná a budoucí znění ze sbírek `sb` a `sm`, bez novel a zrušených předpisů (`esbirka_scope.py`). Upřesnění viz otevřená otázka 7.
- [x] Spočítat paragrafy v rozsahu: 72 tisíc paragrafů, 63 tisíc článků a 10 tisíc příloh v účinných zněních 8 219 aktů.
- [x] Zkontrolovat licenční podmínky v NKOD: bez autorských děl, databázových práv a osobních údajů (CC0).
- [x] Složit stromy fragmentů vybraných znění z dumpů 003 a 004 (spojení přes `fragment-id`) a předat je chunkeru místo SPARQL: `esbirka_load.py import` a `chunk`, úložiště `fragments.sqlite` (viz Složení znění z dumpů). Výsledek se shoduje se SPARQL chunk po chunku. Výřezy dumpů 003 a 004 jsou v `tests/fixtures/dumps/`.
- [x] Naindexovat celou Sbírku ze souborů chunků (`indexer.py`) a ověřit server nad ní: 8. 12. 2026 v kontejneru na GPU, 180 414 chunků za 2 h 44 min (viz Kontejner).
- [ ] Po 15. 1. 2027 ověřit, že se identifikátory fragmentů ustálily (viz NKOD).

### 5. Detekce změn (ruční příkaz)

Popis výsledku je v oddílu Aktualizace.

- [x] Porovnat dump znění s lokálním stavem a vypsat nová, změněná a zmizelá znění: indexer srovná soubory chunků s tabulkou a katalog vyhlášených znění se známými zněními a vypíše souhrn.
- [x] Dotáhnout obsah změněných znění: z celých dumpů, ne přes SPARQL (rozhodnuto 4. 12. 2026).
- [x] Přepočítat embedding jen u chunků se změněným otiskem obsahu, osiřelé chunky smazat: znění, které se liší, se přepíše celé a vektor se počítá jen pro text, jehož otisk databáze ještě nemá. Vada `test_known_defect_index_keeps_stale_content_of_existing_id` je opravená.
- [x] Aktualizovat platnost znění (`valid_to`) v metadatech i u chunků, když ji novela ukončí: u znění ze vstupu ze souboru chunků, u znění mimo rozsah z katalogu (`--catalog`).
- [x] Souhrn po běhu: co přibylo, co se změnilo, co bylo odstraněno.
- [x] Smazat ve výstupu kroku `chunk` soubory znění, která z rozsahu vypadla.
- [x] Ověřit měsíční aktualizaci na dvou skutečných dumpech z různých dnů a změřit, kolik vektorů se přepočítá: dumpy z 8. a 11. 12. 2026, 22 nových a 19 změněných znění, 141 spočítaných a 3 484 převzatých vektorů, 14 min na CPU (13. 12. 2026, viz Aktualizace). Měsíční odstup zopakuje krok 10.8 fáze 10.
- [x] Rozhodnout, jak u zrušeného aktu ukončit platnost jeho posledního znění, když ji e-Sbírka neukončí: znění bez konce, které začalo před zrušením, končí den před zrušením aktu (13. 12. 2026, krok 10.3, viz Aktualizace, Omezení).
- [ ] Později: timer a občasná kontrola úplnosti proti plným dumpům.

### 6. MCP server

První část (hotová 6. 12. 2026, viz Server):

- [x] Identifikace aktu citací („89/2012 Sb.“), identifikátorem nebo zkratkou místo `LIKE` nad názvem souboru; slova z názvu najde `find_act`.
- [x] Filtr podle účinnosti k datu (parametr `date`, výchozí dnes).
- [x] Bezpečné SQL filtry: hodnoty z databáze uzavřené jako literály. Vady `test_known_defect_*_with_apostrophe_breaks_the_query` a `…_by_law_abbreviation_finds_nothing` jsou opravené.
- [x] Nové nástroje: `find_act`, `act_structure`, `changes_since`, `database_info`; `get_paragraph` nahradil `get_provision`, `list_sources` nahradil `database_info`.
- [x] Názvy aktů z dumpu 001, zkratky z `aliases.toml` a členění znění v metadatech (schéma 4, soubor chunků ve formátu 3).
- [x] Způsob hledání za abstrakcí (`SearchMethod`), server o konkrétním neví. Nový způsob je nová položka v `SEARCH_METHODS`, ne větev v nástroji `search_law`.
- [x] Volba způsobu hledání při spuštění serveru (`--search`, `LAW_SEARCH`).
- [x] Výpis podle jednotek z e-Sbírky: označení z `label`, citace aktu, všechny části rozdělené jednotky v `get_provision`, jedno znění aktu.
- [x] Hledání vynechá vyhlášený text aktu, který má ke dni účinné konsolidované znění, stejně jako `get_provision` (připomínka z revize PR 15).
- [x] Databázi bez manifestu server odmítne s radou ji postavit znovu; `OLLAMA_MODEL` a `embedding_backends.open_unverified` zanikly.

Druhá část:

- [x] Fulltextový index v LanceDB. Indexer ho staví vždy, manifest nese jméno analýzy textu (schéma 5). Skloňování a hledání bez diakritiky řeší vlastní analýza s lehkým českým stemmerem (viz Způsoby hledání).
- [x] Hybridní hledání (fulltext + vektory, RRF) jako další `SearchMethod`. Výchozí zůstává vektorové podle měření ze 7. 12. 2026.
- [x] Rozšířit vyhodnocovací nástroj o způsob hledání (`--search`): měří způsob serveru nad korpusem zaindexovaným indexerem. Záznam nese způsob, analýzu textu a ANN index.
- [x] Reranker: změřit přínos a čas na dotaz při přeřazení prvních 50 kandidátů (7. 12. 2026, viz Způsoby hledání: +0,02 až +0,03 nDCG@10, 0,35 s na GPU, 17 s na CPU).
- [x] Rozhodnout, jestli reranker zavést jako volitelný druhý krok: nezavádí se (rozhodnuto 13. 12. 2026, viz Způsoby hledání, Reranker). Server i měsíční aktualizace běží na CPU, kde přeřazení trvá 17 s na dotaz, a přínos +0,02 až +0,03 nDCG@10 je na 120 dotazech v mezích několika dotazů.
- [x] ANN index pro velký objem: `IVF_SQ` s přepočtem kandidátů, ověřený na tabulce velikosti Sbírky.
- [x] Opravit kvalitu vyhledávání přes ANN index: příčinou byla produktová kvantizace `IVF_PQ` (viz Způsoby hledání).
- [x] Katalog všech aktů včetně novel a zrušených předpisů (varianta C): názvy a citace všech aktů z dumpu 002 a vazby novel na akty, které mění (sada 007). Server zná i akty, které nevektorizuje, a říká, kterou novelou znění vzniklo (viz Katalog všech aktů).
- [x] Katalog vede i den zrušení aktu, z nejnovějšího znění v dumpu 001; server ho u aktu uvede (13. 12. 2026, krok 10.3, viz Katalog všech aktů).

**Způsoby hledání** (zadáno 1. 12. 2026). Hybridní a fulltextové hledání je rozhodnuté, přepínání a reranker jsou návrhy. Pořadí: nejdřív výběr embedding modelu (fáze 3), protože rozdíl mezi modely je řádově větší než to, co může přidat reranker. Východiska z měření `bge-m3` na sadě v1 (čísla odpovídají uloženému záznamu z Ollamy, viz Výsledky měření):

- **Prostor pro přeřazení:** správná jednotka je do 20. místa u 95 % dotazů, do 5. u 85 % a první u 58 %. Reranker přeřadí jen to, co první krok našel, takže strop jeho přínosu je Recall prvního kroku v hloubce, ze které bere kandidáty.
- **Výsledky čte LLM,** které si z prvních pěti až deseti vybere samo. Rozhoduje proto spíš pozice do 5 než první místo.
- **Parafráze** jsou nejslabší kategorie: do 20. místa se dostane 77 % cílů. Tam může pomoci jen hlubší výběr kandidátů nebo fulltext.
- **Podobnost není míra jistoty.** První výsledek má podobnost 0,50 až 0,78, když je správný, a 0,46 až 0,75, když není. Pevný práh podobnosti proto špatné výsledky neodfiltruje.
- **Cena rerankeru:** další model (například `bge-reranker-v2-m3`), desítky průchodů modelem na dotaz a běh v procesu, tedy až s backendy z fáze 3. Dlouhá ustanovení se do jeho okna nemusí vejít celá.

Zjištěno 30. 11. 2026: vyhledávání přes ANN index (IVF_PQ, 64 oddílů, 48 podvektorů) vrací slabé výsledky. Na dotaz „kupní smlouva převod vlastnického práva“ nad OZ dá § 1085, § 6 a § 981 s podobností 0,51, přesné hledání bez indexu § 2133, § 2132 a § 1388 s podobností 0,76. Příčina dohledaná a opravená 7. 12. 2026 (viz Způsoby hledání, ANN index).

### 7. Kontejner

Popis výsledku je v oddílu Kontejner.

- [x] Dockerfile s kódem a modelem, databáze ve volume. Dvě varianty (`cpu`, `cuda`), model ve změřené revizi v image (`fetch_model.py`), `compose.yaml`.
- [x] HTTP transport pro dlouho běžící server: `--transport streamable-http`, `--host`, `--allowed-host` s ochranou proti DNS rebinding; server vidí aktualizaci z jiného procesu bez restartu.
- [x] Příkazy pro prvotní naplnění a aktualizaci uvnitř kontejneru: `law_update.py` (stažení dumpů a všechny kroky), v `compose.yaml` služby `index-gpu` a `update`.
- [x] CI staví stage `build` image.
- [ ] Později: zveřejnění image a snímku databáze.
- [x] Uklidit staré verze tabulky po zápisu: indexer po běhu, který něco zapsal, smaže verze tabulky vystřídané před víc než 30 s; databáze po prvotním naplnění 9,4 GB → 1,5 GB (viz Aktualizace, Úklid verzí tabulky, a Kontejner, Omezení).

### 8. Migrace stávajících předpisů

- [x] Přeindexovat stávající české předpisy z e-Sbírky místo z docx: hotovo s prvotním naplněním celé Sbírky z dumpů z 8. 12. 2026 (viz Kontejner). Ověřeno 9. 12. 2026 v `metadata.sqlite` této databáze: všech osm předpisů, které vznikaly z docx, v ní je, a to 300/2008, 90/2012, 297/2016, 250/2017, 12/2020 a 269/2021 s jedním zněním, 89/2012 (OZ) a 67/2013 se zněním účinným od 1. 1. 2026 a budoucím od 1. 1. 2027.
- [x] Rozhodnout o osudu `chunker.py` a souborů v `docs/legal/docx/`: odstraněny 9. 12. 2026 i s celým `docs/legal/chunked/` a závislostí `python-docx`, typ `Chunk` přešel do `src/chunk.py` (viz otevřená otázka 6). Ollama zůstává volitelným backendem (otevřená otázka 3).

### 9. Evropské právo z EUR-Lex

**Plán fáze 9** (schválen 9. 12. 2026). Rozhodnutí jsou v tabulce nahoře (Rozsah, Zdroj práva EU, Znění EU, Odůvodnění EU, Identita EU, Licence EU, Katalog po zdrojích, Rozsah indexu).

- **Ověřeno 9. 12. 2026 na Cellaru:** akt nese ELI, typ, český název, vstup v platnost a konec platnosti. Konsolidovaná znění mají den začátku, ELI a seznam novel (`act_consolidated_consolidates_resource_legal`), konec platnosti ve SPARQL ne. Budoucí znění jsou v datech předem.
- **Formex 4:** konsolidované znění má kořen `CONS.ACT`, platnost v `INFO.CONSLEG` (`START.DATE`, `END.DATE`), členění `DIVISION`, články `ARTICLE` (`TI.ART`, `STI.ART`, `PARAG`, `ALINEA`), přílohy `CONS.ANNEX` a prázdnou preambuli. Novely značí instrukce zpracování `<?CLG.MDFO …?>`. Text z Úředního věstníku má kořen `ACT`, odůvodnění v `PREAMBLE/GR.CONSID/CONSID` a přílohy může mít v samostatných souborech zipu. Akty z doby před rokem 2004 mají český Formex jen u konsolidovaných znění.
- **Společný kód** se nejdřív jen přeskládá, bez změny chování, aby ho chunker EU nemusel kopírovat: klient SPARQL, stahování přes HTTP, dělení dlouhých jednotek a chunk s poli nezávislými na zdroji (`UnitChunk`). `Unit` a `Fragment` e-Sbírky zůstávají, EU má vlastní uzly Formexu.
- **Soubory chunků EU** leží ve vlastním adresáři (`<work>/eurlex/chunks`), protože krok `chunk` e-Sbírky maže soubory, jejichž jméno odpovídá jeho vzoru.
- **Pořadí:** úkoly níže jdou po sobě; druh jednotky `oduvodneni` musí být v `UnitKind` dřív, než indexer dostane první soubor EU.

Úkoly:

- [x] Zapsat plán a rozhodnutí do tohoto dokumentu.
- [x] Přeskládat společný kód:
  - [x] `esbirka_sparql.py` → `sparql_client.py` s povinným endpointem; adresa endpointu e-Sbírky je `esbirka_catalog.SPARQL_ENDPOINT`.
  - [x] `Opener` a bezpečný zápis z `esbirka_download.py` → `http_download.py` (`save_response`); adresa dumpů, `If-Modified-Since` a odpověď 304 zůstaly v `esbirka_download.py`.
  - [x] `esbirka_splitting.py` → `unit_splitting.py` generický nad uzlem s hloubkou, textem a záhlavím (protokol `SplittableNode`; `Fragment` dostal `with_text`).
  - [x] Plánování částí jednotky (`plan_parts`, `part_id`) z `chunker_esbirka.py` do `unit_splitting.py`.
  - [x] `UnitChunk` v `chunk.py`, ze kterého dědí `EsbirkaChunk`; otisk embed textu dává `sealed()`. Chunky všech nahrávek e-Sbírky (limity 8000, 600 a 150 znaků) vyšly před a po přeskládání stejné; v souboru chunků se změnilo jen pořadí klíčů (`act`, `fragment_ids` a `corrections` jsou na konci).
- [x] Druh jednotky `oduvodneni` („bod 12 odůvodnění“, „12. bod odůvodnění“, „odůvodnění 12“) a římská čísla příloh („příloha I“, jen z I, V, X a L) v `law_model.py` a `unit_label.py`; holá „příloha“ je příloha `1`, protože nečíslovanou přílohu zdroje číslují pořadím. Chunker EU to musí dodržet.
- [x] Citace aktů EU v `act_lookup.py`: „(EU) 2024/1183“, „2024/1183“, „nařízení (EU) č. 910/2014“, „směrnice 2002/58/ES“, jedním pravidlem pro oba zdroje, bez větve podle jurisdikce. `parse_citation` rozebírá dotaz i uloženou citaci aktu (dvě čísla v pořadí zdroje, označení řady), takže chunker EU musí uložit citaci v tomto tvaru. Na katalogu 46 134 aktů e-Sbírky (11. 12. 2026) dává pro citaci každého aktu i holá čísla stejné akty jako dřív a navíc najde 12 600 aktů Úředního listu („Ú. l.“, „Ú. l. I“) a čísla s písmenem („n1/1945“, „o1/2000“), které dřívější pravidlo nenašlo; první hledání po spuštění trvá 0,11 s, další 13 ms.
- [x] Katalog aktů a novel nahrazovat jen v rámci zdroje (`replace_act_catalog`), bez změny schématu; předtím spočítat novely bez aktu v katalogu na databázi celé Sbírky (žádná z 38 160). Datum dat po zdrojích přešlo k textům serveru, kde se poprvé použije.
- [x] Indexer s opakovatelným `--catalog` a `--acts`; dva katalogy téhož zdroje odmítne (`DuplicateCatalogError`, stav 1) dřív, než cokoli změní. `--allow-withdrawals` platí pro každý katalog zvlášť.
- [x] Seznam aktů `eurlex_acts.toml` (eIDAS, GDPR, DSA, AI Act, NIS2, jedno prováděcí nařízení) a jeho čtení; model EU (`eurlex_model.py`: identifikátory z ELI, citace z českého názvu); zkratky aktů EU v `aliases.toml` (viz EUR-Lex). Typy uzlů Formexu přibudou s jeho parserem.
- [x] Katalog Cellaru nad `SparqlClient` (`eurlex_catalog.py`) s nahranými odpověďmi pro eIDAS a NIS2 (viz EUR-Lex).
- [x] Platnost a rozsah znění EU, katalog znění a katalog aktů s novelami (`eurlex_versions.py`, viz EUR-Lex).
- [x] Stahování Formexu do cache s pauzou mezi požadavky a limitem velikosti (`eurlex_download.py`, `http_download.PacedOpener`, viz EUR-Lex).
- [x] Parser Formexu (`formex_markup.py`, `eurlex_formex.py`): články, odstavce, body, tabulky, poznámky, členění, přílohy a odůvodnění; výřezy Formexu v `tests/fixtures/formex/` (viz EUR-Lex). Typy uzlů a jednotek (`FormexNode`, `FormexUnit`) jsou v modulech parseru, ne v `eurlex_model`.
- [x] Chunker EU (`chunker_eurlex.py`): odůvodnění v každém znění se stejným otiskem, dělení dlouhých jednotek, jméno souboru chunků (viz EUR-Lex). Soubor chunků skládá `ChunkFile` s `chunk_file.chunk_records`, společným s e-Sbírkou; postup „celá jednotka, nebo části“ je `unit_splitting.chunk_parts`, kontrola jedinečných ID `chunk.require_unique_ids` (zpráva už nemluví o cestě uzlu, kterou zná jen e-Sbírka).
- [x] Příkaz `eurlex_load.py`: metadata všech aktů, nebo nic; obsah znění v rozsahu; chunky a oba katalogy; offline test celé cesty eIDAS přes indexer a `LawLibrary` (viz EUR-Lex). Úklid starých souborů chunků je `chunk_file.remove_stale_chunk_files`, společný s e-Sbírkou. Zkratky aktů EU přibyly už s modelem EU.
- [x] Krok EU v `law_update.py` (`--eurlex-acts`, `--no-eurlex`), jeden běh indexeru nad oběma zdroji; `eurlex_acts.toml` v image.
- [x] Server bez textů natvrdo o Sbírce; u aktů EU zdroj, licence a upozornění, že konsolidované znění není autentické; datum dat po zdrojích (`data_dates()` v metadatech); příklady EU v instrukcích a nástrojích.
- [x] Ověřit na živém Cellaru a na kopii databáze celé Sbírky (počty článků a odůvodnění, nástroje serveru, druhý běh bez stahování a bez vektorů, `law_update` bez `--recreate`) a výsledky zapsat do nového oddílu EUR-Lex.
- [x] Odstranit `chunker_html.py`, jeho test, `docs/legal/html/` a `beautifulsoup4`; sloučit `UnitChunk` s `Chunk`; aktualizovat `CLAUDE.md` (12. 12. 2026). Soubory chunků EU z kroku ověření i všech 7 362 souborů chunků Sbírky vyšly po sloučení bajtově stejné.

### 10. Historie ustanovení, odkazy, historie znění a otevřené drobnosti

**Plán fáze 10** (schválen 13. 12. 2026). Fáze má čtyři okruhy: historii změn po ustanoveních (dump 007), odkazy mezi ustanoveními (dump 008), historii znění starší než první naplnění (otevřená otázka 1) a otevřené drobnosti (měsíční aktualizace na dvou dumpech, zrušené akty, rozhodnutí bez kódu, opravy a účinnost aktů EU). Jak hluboko historii znění dotáhnout a jestli do ní patří i zrušené akty, se rozhodne až podle měření (krok 10.6).

**Zjištěno 13. 12. 2026:**

- **Dump 007** (dumpy z 8. 12. 2026) má 726 481 vazeb. Typ novelizační instrukce (`cis-esb-typ-novelizační-instrukce`): `UPRAVUJE` 454 389, `ZRUSCAST` 129 734, `VKLADA` 124 529, `ZRUSPRED` 14 078, `OPRAVRED` 1 801, `ZAMENUJE` 1 333, `PRECISLUJE` 617. IRI cílového i zdrojového fragmentu nese cestu uzlu ve znění (`…/1918-11-09/dokument/norma/par_1/frag_263`), takže jednotku dá cesta. Na paragraf, přílohu nebo článek míří asi 95 % fragmentů vazeb; zbytek jsou poznámky pod čarou, `norma`, `prefix`, `prilohy` a zdroje bez cesty. Pole `vazba-konsolidační-konflikt` je vždy prázdné, `vazba-konsolidační-účinnost-textem` má 22 vazeb. Katalog aktů z vazeb dosud bere jen dvojici aktů a den (`esbirka_act_dump`).
- **Dump 008** (`PravniAktOdkaz`, 329 MB gz; prozkoumán jen začátek, prvních 3 MB dává 109 880 záznamů) spojuje zdrojový uzel znění (`znění-fragment-zdroj`, např. `…/norma/par_2/frag_201`) se seznamem cílů (`znění-fragment-cíl`: IRI uzlu nebo dokumentu jiného znění a `kotva`, např. `par_1`) a nese citaci cíle (`odkaz-citace-cíl`). Typ vazby (`cis-esb-typ-vazba-odkazu`): `INTUSTAN` ustanovení téhož aktu (63 242 ve vzorku), `JINYPRED` jiný předpis jako celek (20 831), `JINEUSTAN` ustanovení jiného aktu (20 485), `PROVADECI` prováděcí předpis (4 925), `POZNAMKA` poznámka pod čarou (397). Dále příznaky `odkaz-je-statický`, `odkaz-vyžaduje-revizi` a `odkaz-je-externí` (ve vzorku vždy `false`). Záznam se opakuje v každém znění zdrojového aktu a `odkaz-base-id` sdružuje jeho opakování. Celý dump má odhadem přes deset milionů záznamů.
- **Historie znění** (dump 001 z 8. 12. 2026): akty v rozsahu mají 14 928 konsolidovaných znění účinných před dnem dumpu, která v indexu nejsou, s 1 144 041 jednotkami; index má 8 494 znění se 176 915 jednotkami. Polovina z nich (7 216) začala platit před rokem 2013, nejstarší v roce 1918; od roku 2013 jich přibývá 400 až 850 ročně. Zrušené akty sbírek `sb` a `sm` (stejné podtypy, bez čistých novel) jsou další 6 938 akty s 16 875 konsolidovanými zněními a 589 005 jednotkami. Vektor se počítá jen pro text, který databáze nemá, takže skutečná cena bude menší; kolik, ukáže měření.
- **Kód:** zvýšení `SCHEMA_VERSION` vynutí `--recreate`, a tím přepočet všech vektorů (u celé Sbírky téměř tři hodiny na GPU). `metadata.sqlite` migraci nemá, schéma vzniká jen v `reset()`. Indexer při každém běhu registruje všechna znění ze vstupu s jejich členěním a nahrazuje katalogy po zdrojích, metadata se tedy dají měnit bez zásahu do tabulky LanceDB. Indexer načte všechny soubory chunků naráz (u celé Sbírky 835 MB JSON). Funkce, která z cesty uzlu určí jednotku, není; pravidlo „jednotka je nejvnější segment `par_`/`cl_`“ má jen `esbirka_version_dump.count_units`. Chunker bere číslo paragrafu z textu („§ 2a“), ne z cesty, obojí se proto může lišit.

**Rozhodnutí z plánu:**

- **Revize metadat bez přepočtu vektorů.** `SCHEMA_VERSION` dál hlídá jen to, co vyžaduje přestavět tabulku LanceDB. Nové tabulky a sloupce v `metadata.sqlite` jsou aditivní a řídí je číslo revize metadat s řadou kroků migrace (`metadata_migrations.py`), které indexer provede na začátku běhu. Server nad databází starší revize odpoví u nových nástrojů radou spustit `law_update.py`; ostatní nástroje fungují dál.
- **Historie ustanovení z dumpu 007.** Krok `acts` uloží do katalogu aktů (formát 2) i změny jednotek: akt, druh a číslo jednotky, den, novelu a druh změny (vložena, změněna, zrušena, zaměněna, přečíslována, oprava). Jednotku určí nejvnější segment `par_`, `cl_` nebo `priloha_` cesty fragmentu. Shoda čísla z cesty s číslem chunku se změří na celé Sbírce; kde se liší, rozhodne cesta kotvy jednotky z chunků. Změny jednotek se ukládají po zdrojích jako katalog (tabulka `unit_change`). Akty EU historii ustanovení zatím nemají a server to řekne bez větvení podle zdroje.
- **Odkazy z dumpu 008 cestují se zněním.** Krok `import` uloží záznamy, jejichž zdrojový dokument patří vybranému znění (jako uzly dumpu 003), krok `chunk` je zapíše do souboru chunků (formát 4) k znění a indexer je registruje se zněním (tabulka `reference`), takže zůstanou i u znění v historii. Cílem odkazu je akt, nebo akt s jednotkou, bez vazby na znění; akt mimo databázi pojmenuje katalog.
- **Nástroje serveru.** `provision_history(act, unit)` vypíše změny jednotky od nejnovější (den, novela s citací a názvem, druh změny). `provision_references(act, unit, date, direction)` vypíše, na co jednotka odkazuje (`outgoing`), nebo které jednotky znění účinných ke dni odkazují na ni (`incoming`, včetně prováděcích předpisů). `get_provision` dostane jeden řádek o poslední změně a počtu odkazů s odkazem na oba nástroje, `changes_since` uvede u změněné jednotky novelu z její historie.
- **Indexer po souborech.** Nejdřív průchod, který každý soubor přečte, ověří a zahodí, pak zápis po zněních. Záruka, že vadný vstup nic nesmaže, zůstane a paměť přestane růst s počtem souborů. Je to podmínka historie znění.
- **Jedna podfáze, jeden PR,** každá podle pravidel v `CLAUDE.md` a s aktualizací tohoto dokumentu a popisu modulů v `CLAUDE.md`.

Úkoly:

- [x] 10.0 Zapsat plán, zjištění a rozhodnutí do tohoto dokumentu.
- [x] 10.1 Měsíční aktualizace a rozhodnutí bez kódu:
  - [x] Stáhnout čerstvé dumpy do samostatného pracovního adresáře a spustit `law_update.py --no-download` nad kopií databáze celé Sbírky: dumpy z 8. 12. → z 11. 12. 2026 (novější nebyly), 22 nových, 19 změněných a 2 stažená znění, 141 spočítaných a 3 484 převzatých vektorů, 14 min na CPU, špička 8,5 GiB (13. 12. 2026, viz Aktualizace).
  - [x] Zapsat rozhodnutí (13. 12. 2026):
    - Poznámky pod čarou zůstávají mimo limit. Nad kontext `bge-m3` je kvůli nim jen § 1 zákona 481/2012 Sb. a model u něj zkrátí konec poznámky (viz Limit `--max-chars`).
    - Reranker se nezavádí.
    - Přeměření `qwen3-embedding` se uzavírá bez měření.
    - Otázky 7 a 8 mají podklady a doporučení (viz Otevřené otázky).
  - [x] Rozhodnout otevřené otázky 7 a 8 (13. 12. 2026): rozsah zůstává, jak je; znění bez paragrafů, článků a příloh dostanou jednotku „celý text“ (krok 10.9).
- [x] 10.2 Revize metadat (13. 12. 2026): `metadata_migrations.py` (kroky migrace, revize v `PRAGMA user_version`, `NewerMetadataError`), `SqliteMetadataStore.migrate()`, `revision()` a `require_revision()` (`OutdatedMetadataError`), `reset` maže všechny tabulky a provede všechny kroky v jedné transakci; indexer existující databázi doplní a novější revizi odmítne; server chybu starší revize přeloží na radu spustit `law_update.py`. Testy i nad databází ve schématu 5 bez revize. Zkušební krok nad metadaty celé Sbírky (7 388 znění, 46 153 aktů katalogu) trval 0,01 s a data zachoval. Seznam kroků je zatím prázdný, první přidá krok 10.3.
- [x] 10.3 Zrušené akty (13. 12. 2026, viz Aktualizace, Omezení, a Katalog všech aktů):
  - Spočítáno na dumpu 001 z 11. 12.: konsolidovaná znění zrušených aktů ukončuje e-Sbírka sama, bez konce zůstávají jen vyhlášená znění (16 284, v databázi dvě).
  - `import` ukončí každé znění zrušeného aktu bez konce, které začalo před zrušením, den před zrušením (`esbirka_scope.end_at_repeal`); soubory chunků i katalog znění pak souhlasí.
  - Krok `acts` čte i dump 001 a katalog aktů (formát 2) nese zrušení; revize metadat 1 je první krok migrace (`catalog_act.repealed_on`).
  - Server uvede „zrušen s účinností od …“ ve `find_act`, u aktu mimo databázi a u chybějícího znění.
- [x] 10.4 Historie ustanovení (13. 12. 2026, viz Historie ustanovení):
  - Výřez dumpu 007 je v `tests/fixtures/dumps/links_excerpt.json`.
  - Jednotku dá cesta fragmentu a změny jednotek vzniknou z vazeb (`esbirka_act_dump.unit_changes_from_items`). Ukládají se do katalogu aktů ve formátu 3 a do tabulky `unit_change` (revize metadat 2).
  - `LawLibrary.provision_history` a nástroj `provision_history`; `get_provision` končí poslední změnou a `changes_since` uvádí u jednotek novely.
  - Změřeno: jednotku má 94 % vazeb na akty databáze a číslo z cesty se s chunkem neshoduje u 0,1 %. Z 1 447 změn katalogu u jednotek obou znění se 99,7 % podle otisků opravdu liší, naopak 77 % lišících se jednotek změnu v katalogu má (e-Sbírce chybějí vazby hlavně u budoucích znění).
  - Řádek `get_provision` zatím nemá počet odkazů, ten přidá krok 10.5.
- [x] 10.5 Odkazy (13. 12. 2026, viz Odkazy mezi ustanoveními):
  - Prošel celý dump 008: 12,2 mil. záznamů, ze znění v rozsahu 902 885. Po vynechání poznámek, zdrojů a cílů mimo jednotku a odkazů uvnitř jednotky zbude 224 684 odkazů; dvě třetiny míří na jednotku. V `fragments.sqlite` zaberou 31 MB, v `metadata.sqlite` 37 MB.
  - Výřez dumpu 008 je v `tests/fixtures/dumps/references_excerpt.json`.
  - Pravidlo jednotky podle cesty uzlu má vlastní modul `esbirka_unit_path`, sdílený s historií ustanovení. Parser dumpu je `esbirka_reference_dump`.
  - Odkazy cestují tabulkou `unit_reference` ve `fragments.sqlite` a souborem chunků ve formátu 4 do tabulky `unit_reference` v `metadata.sqlite` (revize metadat 3).
  - `LawLibrary.references` a nástroj `provision_references` (`outgoing`, `incoming`, bez jednotky odkazy na předpis jako celek); `get_provision` uvádí počet odkazů.
  - `law_update.py` stahuje i dump 008.
- [x] 10.6 Historie znění:
  - [x] Změřit pro hranice „všechna znění“, „od 1. 1. 2014“ a „od 1. 1. 2020“, zvlášť pro akty v rozsahu a se zrušenými akty (13. 12. 2026, viz Historie znění).
  - [x] Rozhodnout hranici a zrušené akty (otevřená otázka 1): od 1. 1. 2020 bez zrušených aktů, nastavitelné (13. 12. 2026).
  - [x] Indexer po souborech: vstup se zkontroluje celý, znění se čte znovu až při zápisu.
  - [x] Volba rozsahu v `esbirka_scope` (`History`, `VersionScope`, `DEFAULT_HISTORY_FROM`) přes `esbirka_load.py import` a `law_update.py` (`--history-from`, `--no-history`, `--repealed-acts`, v `law_update.py` i `--recreate`).
  - [x] Naplnit na GPU nad kopií databáze a ověřit server k minulým dnům (13. 12. 2026: 1 h 50 min, 34 049 vektorů; viz Historie znění).
  - [x] Špička paměti indexeru (19,7 GB) pochází z arén glibc; obraz nastavuje `MALLOC_ARENA_MAX=8` (simulace 6,7 GB).
- [x] 10.7 EU, otevřené otázky 9 a 10 (15. 12. 2026):
  - Podklady z Cellaru: opravy aktů seznamu po jazycích a typy dnů vstupu v platnost a použitelnosti (viz Otevřené otázky).
  - Rozhodnuto ukazovat české opravy a dny použitelnosti; text dál platí od vstupu v platnost.
  - Revize metadat 4, katalog aktů ve formátu 4, dotazy Cellaru a řádky odpovědí serveru (viz EUR-Lex, Opravy a použitelnost).
  - Ověřeno na živém Cellaru a nad kopií metadat databáze celé Sbírky.
- [ ] 10.8 Po 15. 1. 2027: ověřit ustálení identifikátorů fragmentů (úkol fáze 4) a zopakovat měsíční aktualizaci nad dumpy s měsíčním odstupem.
- [x] Server uvolní model pro dotazy po 15 minutách bez hledání (`idle_embedder`, `LAW_MODEL_IDLE_MINUTES`, `--model-idle-minutes`; 14. 12. 2026): v kontejneru nad databází s historií 2,7 GB po hledání, 1,1 GB po uvolnění, nové načtení 1,6 s. Server přes stdio tak může běžet s Claude Desktop a mezi hledáními paměť modelu nedrží.
- [x] 10.9 Jednotka „celý text“ (otevřená otázka 8, 15. 12. 2026):
  - `UnitKind.WHOLE_TEXT` a označení „celý text“.
  - Chunker složí celý text znění bez jednotek a `esbirka_load.py chunk` takové znění nepřeskočí.
  - Podle dat a rozhodnutí uživatele opraveny i preambule s vnořenými články, rozvolněné přílohy, články `ClanekMS` a číslo přílohy bez záhlaví.
  - Změřeno na celé Sbírce a ověřeno na malé databázi (viz Celý text a jednotky smluv).
  - Po sloučení spustit aktualizaci na GPU (25,7 tis. vektorů).
- [x] Rozebrat text, který ve zněních s jednotkami leží mimo všechny chunky (17. 12. 2026: 7,2 % znaků, z toho dvě třetiny vydání ADR, RID a ADN; viz Text mimo jednotky).
- [x] 10.10 Text mimo jednotky podle rozhodnutí otevřené otázky 12 (18. 12. 2026, jen číslované body):
  - `UnitKind.POINT` a označení „bod 1.1.3“; vnořený bod vrátí bod, ve kterém leží.
  - Kapitola je prvek členění. Preambule končí jen před prvkem členění s jednotkou.
  - Smlouva v příloze bez nadpisu se jmenuje záhlavím přílohy a breadcrumb vynechá prvek bez názvu.
  - Změřeno na celé Sbírce a ověřeno na malé databázi (viz Body kapitol).
  - Po sloučení spustit aktualizaci na GPU (23,2 tis. vektorů).

Později:

- [ ] Opravy dat (`corrections/`) pro akty EU, kdyby se ukázaly potřebné.
- [ ] Historie ustanovení aktů EU (Formex značí novely instrukcemi `<?CLG.MDFO …?>`).
