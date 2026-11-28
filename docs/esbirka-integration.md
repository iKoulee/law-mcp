# Rozšíření na celou Sbírku zákonů přes e-Sbírku

Stav k 27. 11. 2026. Dokument shrnuje, na čem jsme se dohodli, co je ověřeno na datech, co zůstává otevřené a jaké úkoly z toho plynou. Pravidla vývoje (TDD, SOLID, Clean Code) jsou v `CLAUDE.md`.

## Cíl

Rozšířit Law MCP server z devíti ručně stažených předpisů na celou Sbírku zákonů a mezinárodních smluv, se zdrojem v otevřených datech e-Sbírky a s mechanismem pro dotahování nové legislativy.

## Dohodnutá rozhodnutí

| Oblast | Rozhodnutí |
|---|---|
| Zdroj dat | Jen otevřená data e-Sbírky. REST API nepoužíváme, protože vyžaduje registraci přes datovou schránku. |
| Rozsah | Sbírka zákonů a mezinárodní smlouvy. Evropské právo z EUR-Lex až jako další krok. |
| Aktualizace | Nejdřív ruční spuštění detekce změn, přibližně jednou měsíčně. Timer až později. |
| Embeddingy | Zbavit se závislosti na externím kontejneru s Ollamou. |
| Balení | Celý projekt do vlastního kontejneru. |
| Provoz | Databáze běží v první řadě lokálně. Sdílení image v registru je možnost do budoucna. |
| Python | Zůstává 3.14. Ověřeno 28. 11. 2026: všichni kandidáti na embedding v procesu mají pro cp314 binární wheely na linux x86_64 i aarch64 (viz níže). |
| Kvalita | Vývoj podle TDD, kód podle SOLID a Clean Code. |

## Návrhy, které ještě nejsou potvrzené

- **Embedding přímo v procesu serveru** (sentence-transformers nebo ONNX) místo Ollamy přibalené do kontejneru. Ollama je potřeba jen na embeddingy a ve stejném kontejneru by znamenala druhý proces a větší image.
- **Dvě úložiště:** relační vrstva (SQLite nebo DuckDB) pro akty, znění a vazby, LanceDB jen pro vektory.
- **Vektorizovat jen účinná a už vyhlášená budoucí znění**, metadata držet pro všechno. Novely samotné a zrušené předpisy nevektorizovat.
- **Účinnost řešit filtrem při dotazu:** chunk nese platnost od/do a server filtruje k dnešnímu datu. Budoucí znění jsou v datech předem, takže denní přepínání účinnosti není potřeba a měsíční synchronizace stačí.
- **Image obsahuje kód a model, databáze žije ve volume.** Dlouho běžící kontejner s HTTP transportem místo stdio.
- **Snímek databáze jako samostatný artefakt** s manifestem (model, dimenze, datum dat, verze schématu) pro případné sdílení.
- **Hybridní vyhledávání** (fulltext + vektory) a filtry podle typu aktu.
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
- Mezinárodní smlouvy mají strukturovaný text, člení se ale na články (`Clanek`) a vlastní text smlouvy je v příloze sdělení (`Block_Priloha_Norma`).

Neověřeno:

- Skutečný tvar dat v dumpech (znám jen příklady z příručky), včetně pole s časem poslední změny znění, které ve SPARQL není vidět.
- Stabilita identifikátorů fragmentů. Web varoval před změnami do 15. 1. 2026, stránka je naposledy aktualizovaná 2. 7. 2025.
- Limity SPARQL endpointu (počet řádků, četnost dotazů) a jeho aktuálnost vůči dumpům.
- Licenční podmínky datových sad v NKOD.
- Počet paragrafů v účinných zněních celé Sbírky, a tedy doba prvotního indexování.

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

Do `pyproject.toml` se kandidáti zatím nepřidávají, to je úkol fáze 3. Pro kontejner (fáze 7) je potřeba brát torch z CPU indexu `https://download.pytorch.org/whl/cpu`, jinak image naroste o knihovny CUDA.

## Výsledky prototypu

`src/chunker_esbirka.py` skládá chunky po paragrafech ze SPARQL endpointu, `tools/compare_chunks.py` je porovnává se stávajícími chunky z docx.

| | OZ (89/2012) | ZOK (90/2012) |
|---|---|---|
| Počet § | 3 106 = 3 106 | 791 = 791 |
| Shodný text | 3 105 | 689 |
| Shodný nadpis | 3 106 | 790 |
| Shodná hierarchie | 0 | 566 |

Všechny rozdíly jsou vady `chunker.py`, které současný index obsahuje:

- **Skupinové nadpisy:** nadpis nad skupinou paragrafů se lepí na konec textu předchozího paragrafu (100 § v ZOK) nebo do názvu oddílu v hierarchii (865 § v OZ).
- **Poslední paragraf** přibírá podpisy a poznámky pod čarou (§ 3081 OZ, § 786 ZOK).
- **Pododdíl přepisuje oddíl** v hierarchii (1 535 § v OZ).
- **Chybí označení části** („ČÁST PRVNÍ“) v hierarchii OZ.
- **§ 255 ZOK:** nerozpoznaný nadpis zůstal v textu.

Omezení prototypu:

- Vznikl bez testů. Jeho chování teď zachycují charakterizační testy (76 testů, běží offline), návrh ale pravidla v `CLAUDE.md` ještě nesplňuje.
- **Výběr znění má vadu:** vyhlášené znění (`…/0000-00-00`) nemá konec účinnosti a začíná stejný den jako první znění, takže pro data před prvním konsolidovaným zněním (u OZ 2012–2013) vyhraje místo něj. Zachyceno testem `known_defect`.
- Nadpis vnořený hlouběji v paragrafu se zahodí (není nadpisem ani součástí textu). V datech OZ se nevyskytuje.
- Zpracovává jen paragrafy, ne články.
- Pravidlo pro dosah skupinového nadpisu je heuristika (platí do dalšího nadpisu nebo konce nadřazeného prvku).
- Nedělí dlouhé paragrafy (§ 3080 OZ má 48 tisíc znaků).
- Nové chunky nejsou zaindexované, prošly jen `indexer.py --dry-run`.

## Otevřené otázky

1. **Historie znění:** stačí aktuální stav, nebo mají jít dotazy typu „znění k 1. 1. 2020“?
2. **Embedding model:** který model a v jakém běhovém prostředí. Změna modelu znamená přepočítat celý index.
3. **Ollama:** úplně vypustit, nebo přibalit do kontejneru?
4. **Skupinové nadpisy:** kde přesně končí jejich dosah.
5. **Dlouhé paragrafy a přílohy:** jak je dělit.
6. **Co se stávajícím `chunker.py`:** opravit, nebo po přechodu na e-Sbírku odstranit?

## Úkoly

Pořadí odpovídá závislostem. Každý úkol se řeší podle pravidel v `CLAUDE.md`.

### 0. Základ pro TDD

- [x] Přidat `pytest` jako vývojovou závislost a založit `tests/`.
- [x] Rozhodnout cílovou verzi Pythonu podle dostupnosti závislostí pro embedding: zůstává 3.14.
- [x] Charakterizační testy pro `chunker_esbirka.py` nad malými nahranými odpověďmi SPARQL.
- [x] Charakterizační testy pro `tools/compare_chunks.py`.
- [x] Charakterizační testy pro `indexer.py` a `mcp_law_server.py` před jejich úpravami (`tests/test_indexer.py`, `tests/test_mcp_law_server.py`). Ollamu v nich nahrazuje deterministický `FakeEmbeddings` a LanceDB je skutečná v `tmp_path`. Vedle vad, na které odkazují úkoly níže, zachycují `known_defect` testy i drobnosti indexeru: chunk bez `char_count` skončí `KeyError` a `--dry-run` nad prázdným vstupem `ZeroDivisionError`.
- [x] Vyřešit adresář `.cluade/`: smazán. Byl to překlep za `.claude/` a agent v něm patřil jinému projektu (Django), pravidla kvality jsou v `CLAUDE.md`.

### 1. Chunker e-Sbírky

- [ ] Oddělit SPARQL klienta od skládání chunků za abstrakci, aby šel v testech nahradit (dnes testy nahrazují `urllib.request.urlopen`).
- [ ] Opravit výběr znění, aby vyhlášené znění nevyhrávalo nad konsolidovaným.
- [ ] Podpora aktů členěných na články (mezinárodní smlouvy, ústavní zákony).
- [ ] Zpracování příloh, preambulí a poznámek pod čarou.
- [ ] Dělení dlouhých paragrafů.
- [ ] Ověřit pravidlo pro dosah skupinového nadpisu.
- [ ] Ověřit prototyp na dalších předpisech z `docs/legal/chunked/` a na vyhlášce a nařízení vlády.

### 2. Datový model

- [ ] Navrhnout schéma metadat: akt, znění, chunk s ELI a platností od/do.
- [ ] Identita chunku nezávislá na souboru a prefixu (dnes `oz_§_6`). Chunky z e-Sbírky mají stejná `id` jako chunky z docx a indexer je jako duplikáty tiše zahodí (`test_known_defect_esbirka_chunks_are_dropped_as_duplicates_of_docx_chunks`).
- [ ] Přeskakování § vázat na akt, ne jen na číslo. Dnes `--skip 3080` vyřadí § 3080 ze všech předpisů (`test_known_defect_skip_paragraphs_ignores_the_source`).
- [ ] Manifest databáze: model, dimenze, datum dat, verze schématu.
- [ ] Schéma připravit na jiný zdroj než e-Sbírku (EUR-Lex: CELEX, články).

### 3. Embedding bez Ollamy

- [ ] Sestavit sadu testovacích dotazů se známými správnými paragrafy.
- [ ] Porovnat `nomic-embed-text` s vícejazyčnými modely (bge-m3, multilingual-e5) na stávajících předpisech.
- [ ] Zavést abstrakci pro embedding a implementaci běžící v procesu.
- [ ] Změřit rychlost a odhadnout dobu prvotního indexování celé Sbírky.

### 4. Prvotní naplnění z dumpů

- [ ] Ověřit skutečný tvar dumpů 001–004 na vzorku.
- [ ] Proudové zpracování dumpů bez načtení celého souboru do paměti.
- [ ] Výběr rozsahu: účinná a budoucí znění ze sbírek `sb` a `sm`, bez novel a zrušených předpisů.
- [ ] Spočítat paragrafy v rozsahu.
- [ ] Zkontrolovat licenční podmínky v NKOD.

### 5. Detekce změn (ruční příkaz)

- [ ] Porovnat dump znění s lokálním stavem a vypsat nová, změněná a zmizelá znění.
- [ ] Dotáhnout detail změněných aktů přes SPARQL.
- [ ] Přepočítat embedding jen u chunků se změněným otiskem obsahu, osiřelé chunky smazat. Dnes indexer u existujícího `id` ponechá starý obsah (`test_known_defect_index_keeps_stale_content_of_existing_id`).
- [ ] Souhrn po běhu: co přibylo, co se změnilo, co bylo odstraněno.
- [ ] Později: timer a občasná kontrola úplnosti proti plným dumpům.

### 6. MCP server

- [ ] Identifikace aktu citací („89/2012 Sb.“) místo `LIKE` nad názvem souboru. Filtr `oz`, který slibuje docstring, dnes nenajde nic (`test_known_defect_search_source_filter_by_law_abbreviation_finds_nothing`).
- [ ] Filtr podle účinnosti k datu.
- [ ] Nahradit skládání SQL filtrů z řetězců (`source LIKE '%{source_filter}%'`) bezpečnou variantou. Apostrof ve filtru nebo v čísle § dotaz rozbije (`test_known_defect_*_with_apostrophe_breaks_the_query`).
- [ ] Nové nástroje: dohledání aktu, struktura aktu, co se změnilo od data.
- [ ] Hybridní vyhledávání a ANN index pro velký objem.

### 7. Kontejner

- [ ] Dockerfile s kódem a modelem, databáze ve volume.
- [ ] HTTP transport pro dlouho běžící server. Dnešní `--transport sse --port …` skončí `TypeError`, protože `FastMCP.run()` parametr `port` nemá (port se nastavuje v `FastMCP(...)`). Našel to mypy, v `src/mcp_law_server.py` je to označené `type: ignore[call-arg]`. Oprava začne testem, který vadu zachytí, a tedy vytažením `main()` z bloku `__main__`.
- [ ] Příkazy pro prvotní naplnění a aktualizaci uvnitř kontejneru.
- [ ] Později: zveřejnění image a snímku databáze.

### 8. Migrace stávajících předpisů

- [ ] Přeindexovat stávající české předpisy z e-Sbírky místo z docx.
- [ ] Rozhodnout o osudu `chunker.py` a souborů v `docs/legal/docx/`.

### 9. Později

- [ ] Evropské právo z EUR-Lex.
- [ ] Odkazy mezi ustanoveními (sada 008) a historie novelizací (sada 007).
- [ ] Historie znění, pokud o ní rozhodneme.
