# Vyhodnocení embedding modelů

Podklady pro výběr embedding modelu měřením (fáze 3 v `docs/esbirka-integration.md`). Každý kandidát se měří nad stejnými chunky a stejnými dotazy, přesným hledáním bez ANN indexu.

Od 7. 12. 2026 se měří i způsoby hledání serveru (fáze 6): s `--search vector`, `fulltext` nebo `hybrid` nástroj zaindexuje korpus indexerem do dočasné databáze, i s fulltextovým a ANN indexem, a dotazy položí stejně jako server. Výsledky jsou v `docs/esbirka-integration.md`, Způsoby hledání.

```bash
PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
  --model BAAI/bge-m3 --device cuda --search hybrid \
  --license MIT --hardware "RTX 4070 12 GB, Ryzen 9 7950X3D"
```

| Co | Kde |
|---|---|
| Korpus (neměnný) | `corpus/v1/`; pro volbu limitu `--max-chars` ještě `corpus/v2/` až `v4/` |
| Sada dotazů | `queries/v1.toml` |
| Záznamy měření | `results/<model>/<čas>__<backend>__<revize>.json` |
| Nástroj | `tools/evaluate_embedding.py` |

## Korpus v1

Jedenáct předpisů z e-Sbírky ve znění účinném 1. 12. 2026, dělených s `--max-chars 8000`: 4 731 chunků. Vyhodnocuje se 4 724 chunků ve 4 671 jednotkách, protože § 3080 občanského zákoníku (seznam zrušených předpisů) se přeskakuje stejně jako v ostrém indexu.

| Soubor | Předpis | Znění | Chunky |
|---|---|---|---|
| `sb_1993_1.json` | Ústava | 2026-01-01 | 115 |
| `sb_2004_235.json` | zákon o DPH | 2026-01-01 | 365 |
| `sb_2007_361.json` | NV o ochraně zdraví při práci | 2026-09-01 | 114 |
| `sb_2008_300.json` | zákon o datových schránkách | 2026-01-01 | 40 |
| `sb_2012_89.json` | občanský zákoník | 2026-01-01 | 3 112 |
| `sb_2012_90.json` | zákon o obchodních korporacích | 2024-07-19 | 791 |
| `sb_2013_67.json` | zákon o službách spojených s užíváním bytů | 2026-01-01 | 19 |
| `sb_2016_297.json` | zákon o službách vytvářejících důvěru | 2023-04-01 | 22 |
| `sb_2017_250.json` | zákon o elektronické identifikaci | 2023-04-01 | 27 |
| `sb_2020_12.json` | zákon o právu na digitální služby | 2026-11-01 | 54 |
| `sb_2021_269.json` | zákon o občanských průkazech | 2026-11-01 | 72 |

Každý soubor vznikl 1. 12. 2026 tímto příkazem:

```bash
uv run python src/chunker_esbirka.py sb/2012/89 --date 2026-12-01 --max-chars 8000 \
  --output evaluation/corpus/v1/sb_2012_89.json
```

Korpus se nemění. Jiné dělení, jiná znění nebo další předpisy jsou nový korpus s vlastním `corpus.toml`; záznamy měření nesou verzi korpusu a otisky jeho souborů.

## Korpusy v2 až v4

Tytéž předpisy v týchž zněních jako ve v1, jen dělené s nižším limitem. Vznikly 2. 12. 2026 stejným příkazem s jiným `--max-chars`, aby šlo změřit, jestli limit mění kvalitu hledání (viz `docs/esbirka-integration.md`, Limit `--max-chars`). Jednotky jsou stejné jako ve v1, takže na ně platí sada dotazů v1. Modely se dál porovnávají nad v1.

| Korpus | `--max-chars` | Vyhodnocuje se chunků |
|---|---|---|
| `v1` | 8 000 | 4 724 |
| `v2` | 4 000 | 4 823 |
| `v3` | 2 000 | 5 159 |
| `v4` | 1 000 | 6 422 |

Do limitu se počítá záhlaví a text jednotky. Poznámky pod čarou se k embed textu připojují navíc, takže chunk s dlouhými poznámkami limit přesáhne.

Nad jiným korpusem než v1 se měří s volbou `--corpus`:

```bash
PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
  --model BAAI/bge-m3 --device cuda --corpus evaluation/corpus/v2 \
  --license MIT --hardware "RTX 4070 12 GB, Ryzen 9 7950X3D"
```

## Sada dotazů v1

120 dotazů, 15 v každé kategorii. Správné jednotky se zapisují jako `AKT:JEDNOTKA:ČÍSLO` a test `tests/test_evaluation_data.py` hlídá, že je korpus obsahuje.

| Kategorie | Co zkouší |
|---|---|
| `lay` | laický popis situace |
| `legal_term` | právní termín, který v ustanovení je |
| `paraphrase` | parafrázi beze slov shodných s ustanovením |
| `keyword` | krátké heslo |
| `no_diacritics` | češtinu bez diakritiky |
| `english` | anglický dotaz na český text |
| `cross_act` | podobnou úpravu ve více předpisech, ze kterých je správný jeden |
| `article_or_attachment` | odpověď v článku nebo v příloze |

Sada se po prvním uloženém měření nemění. Oprava dotazu nebo nový dotaz je nová verze (`v2.toml`), jinak by starší záznamy nešly porovnat. První měření jsou uložená od 1. 12. 2026, sada v1 i korpus v1 jsou tedy uzavřené, a od 2. 12. 2026 i korpusy v2 až v4. Hlídají to testy v `tests/test_evaluation_data.py`: selžou, když se otisk sady nebo souborů některého korpusu liší od otisku v uloženém záznamu, nebo když záznam uvádí korpus, který v repozitáři není.

Omezení sady:

- Dotazy a jejich správné jednotky sestavil model Claude a ověřil je proti textu korpusu. Právník je neprošel.
- Relevance je binární a dotaz má jednu nebo dvě správné jednotky. Na řadu dotazů odpovídají i další ustanovení, která sada jako správná nevede, takže metriky jsou spíš dolní odhad.
- Text chunku nenese název předpisu. Dotazy proto nespoléhají na to, že model pozná předpis podle jména, jen podle obsahu ustanovení.

## Metriky

Hlavní metrikou je nDCG@10, vedle ní Recall@1, @5, @10, @20 a MRR@10, celkově i po kategoriích. Hodnotí se jednotky: části téže jednotky se slučují a jednotku zastupuje její nejpodobnější část. Podobnost je přesný kosinus se všemi chunky.

## Měření

Model musí být dostupný v backendu: v Ollamě (`--backend ollama`, výchozí), nebo na Hugging Face pro model v procesu (`--backend sentence-transformers`, vyžaduje `uv sync --extra sentence-transformers`, nebo `--backend onnx`, vyžaduje `uv sync --extra onnx` a běží jen na CPU). Moduly ze `src/` musí být na cestě:

```bash
PYTHONPATH=src uv run python tools/evaluate_embedding.py --model bge-m3 \
  --license MIT --hardware "RTX 4070 12 GB, 32 jader, 61 GB RAM"

# Model, který čeká prefixy, se měří s nimi i bez nich:
PYTHONPATH=src uv run python tools/evaluate_embedding.py --model nomic-embed-text \
  --query-prefix "search_query: " --document-prefix "search_document: " \
  --license Apache-2.0 --hardware "RTX 4070 12 GB, 32 jader, 61 GB RAM"

# Model v procesu; --device určí, jestli běží na GPU (cuda), nebo na CPU (cpu):
PYTHONPATH=src uv run python tools/evaluate_embedding.py --backend sentence-transformers \
  --model intfloat/multilingual-e5-small --device cuda \
  --query-prefix "query: " --document-prefix "passage: " \
  --license MIT --hardware "RTX 4070 12 GB, 32 jader, 61 GB RAM"
```

Prefixy se berou z dokumentace modelu a zapisují se do záznamu. Backend v procesu vypíná výchozí prompt, který má model případně v konfiguraci, takže model dostane jen to, co je na příkazové řádce.

Nástroj vypíše metriky a zapíše záznam. Záznam se zapisuje jen jako nový soubor; existující nepřepíše a skončí chybou.

## Záznam měření

JSON s těmito částmi:

| Klíč | Obsah |
|---|---|
| `measured_at`, `hardware` | kdy a na čem měření běželo |
| `model` | backend, jméno, přesná verze, dimenze, kontext, prefixy, licence |
| `runtime` | běhové prostředí a jeho verze |
| `corpus` | verze, `max_chars`, počet chunků a jednotek, `id` chunků zkrácených na kontext modelu, soubory s otiskem, zněním a dnem stažení |
| `queries` | verze sady, otisk souboru, počet dotazů |
| `search` | způsob hledání: co se porovnává (`vector`), podobnost (`cosine`) a jestli je hledání přesné, tedy bez ANN indexu |
| `speed` | doba a rychlost embeddingu korpusu, průměrná doba dotazu |
| `metrics` | metriky celkově a po kategoriích |
| `results` | každý dotaz: správné jednotky, metriky a prvních 20 nalezených jednotek s podobností |

Z `results` jde každou metriku přepočítat bez nového embeddingu.
