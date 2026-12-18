# legal-mcp: české právo pro AI asistenty

`legal-mcp` je server [MCP](https://modelcontextprotocol.io) (Model Context Protocol), který dává jazykovému modelu přístup k aktuálnímu i historickému znění českých právních předpisů a vybraných předpisů EU. Asistent (Claude Desktop, Claude Code, Open WebUI a jiní klienti MCP) se přes něj ptá databáze sestavené z otevřených dat, takže:

- **cituje přesné znění** ustanovení místo toho, aby ho reprodukoval z paměti;
- **odpovídá k určitému dni**, včetně minulých a už vyhlášených budoucích znění;
- **hledá podle smyslu**: dotaz „odstoupení od smlouvy uzavřené přes internet“ najde § 1829 občanského zákoníku, i když v něm slovo „internet“ není;
- ví, **kterou novelou** se ustanovení měnilo a **co na něj odkazuje**.

Data pocházejí z [e-Sbírky](https://www.e-sbirka.cz) (Sbírka zákonů a Sbírka mezinárodních smluv, otevřená data ve formě nočních dumpů) a z [EUR-Lexu](https://eur-lex.europa.eu) (vybrané předpisy EU v češtině přes Cellar Úřadu pro publikace). Server běží lokálně, databázi si sestavíte sami a nic z vašich dotazů neopouští váš počítač, kromě toho, co si klient (např. Claude) sám pošle svému modelu.

> **Upozornění.** Server není právní rada a databáze nemusí být úplná ani bezchybná. Závazné je jen znění vyhlášené ve Sbírce zákonů a mezinárodních smluv a u předpisů EU jen text zveřejněný v Úředním věstníku EU; konsolidovaná znění slouží pro informaci.

## Obsah

- [Co server umí](#co-server-umí)
- [Co databáze obsahuje](#co-databáze-obsahuje)
- [Požadavky na systém](#požadavky-na-systém)
- [Rychlý start (Docker)](#rychlý-start-docker)
- [Připojení klientů](#připojení-klientů): [Claude Desktop](#claude-desktop), [Claude Code](#claude-code), [Open WebUI](#open-webui), [jiní klienti](#jiní-klienti-mcp)
- [Vytvoření databáze](#vytvoření-databáze)
- [Aktualizace](#aktualizace)
- [Instalace bez Dockeru](#instalace-bez-dockeru)
- [Konfigurace](#konfigurace)
- [Řešení problémů](#řešení-problémů)
- [Pro vývojáře](#pro-vývojáře)
- [Licence dat](#licence-dat)

## Co server umí

Server nabízí osm nástrojů. Akt se jmenuje citací (`89/2012 Sb.`, `nařízení (EU) 2016/679`), zkratkou (`OZ`, `GDPR`) nebo se najde nástrojem `find_act`. Bez data platí znění účinné dnes, datum `RRRR-MM-DD` vybere znění účinné k jinému dni.

| Nástroj | K čemu |
|---|---|
| `search_law` | Hledání ustanovení podle smyslu dotazu, ve všech předpisech nebo v jednom, ve zněních účinných ke dni. |
| `get_provision` | Celé ustanovení (`§ 2079`, `čl. 5`, `příloha č. 2`, `bod 12 odůvodnění`, `bod 1.1.3` u ADR a RID, `preambule`, `celý text` u sdělení a smluv bez článků) ve znění účinném ke dni, s poznámkami pod čarou, poslední změnou a počtem odkazů. |
| `find_act` | Dohledání předpisu podle citace, zkratky nebo slov z názvu; zná i předpisy, jejichž text databáze nemá (novely, zrušené předpisy). |
| `act_structure` | Členění předpisu (části, hlavy, díly, oddíly) s rozsahem paragrafů, volitelně jen prvky s daným slovem v nadpisu. |
| `changes_since` | Znění, která mezi dvěma dny nabyla účinnosti, novely, ze kterých vznikla, a změněné, nové a zrušené jednotky. |
| `provision_history` | Kdy a kterou novelou bylo ustanovení vloženo, změněno, opraveno nebo zrušeno. |
| `provision_references` | Na co ustanovení odkazuje, nebo která ustanovení odkazují na něj (včetně prováděcích předpisů). |
| `database_info` | Kolik aktů a znění databáze má a k jakému dni jsou data každého zdroje. |

Příklady otázek, na které asistent s tímto serverem odpoví z textu předpisů:

- „Jaký byl limit obratu pro registraci k DPH v roce 2021 a jaký je dnes?“
- „Které paragrafy zákoníku práce změnila novela 281/2023 Sb.?“
- „Co říká § 2079 občanského zákoníku a které předpisy na něj odkazují?“
- „Najdi v GDPR, kdy je zpracování osobních údajů zákonné.“

## Co databáze obsahuje

Po výchozím naplnění (stav prosinec 2026):

- **Sbírka zákonů a Sbírka mezinárodních smluv:** všechny zákony, nařízení, vyhlášky, ústavní zákony a mezinárodní smlouvy, které nejsou zrušené (asi 7 100 aktů). Vynechány jsou čisté novely (jejich obsah je v konsolidovaném znění měněného předpisu) a zrušené předpisy.
- **Znění:** znění účinné dnes, budoucí znění, která už e-Sbírka vyhlásila, a historie od 1. 1. 2020 (každé znění, které bylo účinné v některý den od toho data). Celkem asi 12 000 znění a 580 000 úseků textu.
- **Předpisy EU** ze seznamu [`eurlex_acts.toml`](eurlex_acts.toml): eIDAS, prováděcí nařízení 2015/1502, GDPR, DSA, NIS2 a AI Act, v konsolidovaných zněních a s body odůvodnění. U každého předpisu server uvádí, od kdy se použije, když se to liší od vstupu v platnost (AI Act, GDPR). `changes_since` uvádí i opravy jeho českého textu. Seznam si můžete upravit.
- **Katalog všech aktů** (asi 46 000) s novelami, zrušeními a historií změn jednotlivých ustanovení, takže server pojmenuje i předpisy, jejichž text nemá.
- **Odkazy mezi ustanoveními** z e-Sbírky.

Začátek historie i zařazení zrušených předpisů se dají změnit (viz [Vytvoření databáze](#vytvoření-databáze)).

Známá omezení: asi 1 100 znění, většinou velmi starých předpisů, nemá v e-Sbírce text rozdělený na paragrafy a server je nemá. Zkratky předpisů zná server jen pro asi 25 nejběžnějších předpisů ([`aliases.toml`](aliases.toml)); ostatní najde podle citace nebo názvu.

## Požadavky na systém

| | Server | Prvotní naplnění | Měsíční aktualizace |
|---|---|---|---|
| **Procesor / GPU** | libovolné x86-64 CPU | NVIDIA GPU s CUDA (ověřeno na RTX 4070 12 GB), jinak CPU | CPU stačí |
| **Paměť RAM** | 2,7 GB při hledání, 0,2–1,1 GB po uvolnění modelu | 12 GB | 8 GB |
| **Čas** | odpověď 0,05–0,2 s, první hledání 2–6 s (načtení modelu) | asi 3,5 h na GPU, přes den na CPU | 10–20 min |
| **Síť** | není potřeba | stažení 2,3 GB dumpů | stažení změněných dumpů |

**Místo na disku:**

| Co | Velikost |
|---|---|
| Image `legal-mcp:cpu` (server a aktualizace) | 6 GB |
| Image `legal-mcp:cuda` (prvotní naplnění na GPU, po naplnění ho lze smazat) | 14 GB |
| Databáze (`law_db`) | 9,2 GB |
| Pracovní adresář aktualizace (dumpy 2,3 GB, úložiště fragmentů 2,2 GB, soubory chunků 3 GB) | 7,5 GB |

Počítejte s asi 25 GB volného místa pro data a s rezervou během aktualizace, kdy databáze dočasně drží starší verze tabulky.

**Software:** Docker (s Compose v2) a pro naplnění na GPU [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Bez Dockeru Python 3.14 a [uv](https://docs.astral.sh/uv/) (viz [Instalace bez Dockeru](#instalace-bez-dockeru)).

Embedding model ([BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3), 2,3 GB) je součástí image a server ho používá bez připojení k internetu.

## Rychlý start (Docker)

```bash
git clone https://github.com/iKoulee/law-mcp.git legal-mcp
cd legal-mcp
```

1. **Sestavte image.** Varianta `cpu` slouží serveru a měsíčním aktualizacím, varianta `cuda` prvotnímu naplnění na GPU:

   ```bash
   docker build -t legal-mcp:cpu .
   docker build --build-arg TORCH_VARIANT=cuda -t legal-mcp:cuda .
   ```

2. **Naplňte databázi.** Stáhne dumpy e-Sbírky, načte předpisy EU z EUR-Lexu a vše zaindexuje do `./data` (jiný adresář nastaví proměnná `LAW_DATA`):

   ```bash
   docker compose --profile gpu run --rm index-gpu
   ```

   Bez GPU použijte variantu `cpu` (trvá přes den):

   ```bash
   docker compose --profile update run --rm update
   ```

3. **Spusťte server.** Poslouchá na `http://localhost:8765/mcp` a po restartu počítače se spustí sám:

   ```bash
   docker compose up -d law
   ```

4. **Připojte klienta** (viz [Připojení klientů](#připojení-klientů)) a zeptejte se třeba: „Použij nástroj database_info.“

## Připojení klientů

Server mluví dvěma transporty MCP:

- **Streamable HTTP**: jeden běžící server pro všechny klienty (`docker compose up -d law`, adresa `http://localhost:8765/mcp`). Hodí se pro Claude Code, Open WebUI a další klienty, kteří umí MCP přes HTTP.
- **stdio**: klient si server spustí sám jako podproces (např. `docker run -i …`) a ukončí ho s koncem sezení. Hodí se pro Claude Desktop: server běží, jen když běží klient.

### Claude Desktop

Claude Desktop spouští místní servery MCP přes stdio. Otevřete **Settings → Developer → Edit Config** (soubor `claude_desktop_config.json`: v macOS `~/Library/Application Support/Claude/`, ve Windows `%APPDATA%\Claude\`) a doplňte:

```json
{
  "mcpServers": {
    "law": {
      "command": "docker",
      "args": [
        "run", "-i", "--rm", "--pull", "never", "--network", "none",
        "-v", "/absolutni/cesta/k/legal-mcp/data:/data",
        "legal-mcp:cpu",
        "python", "src/mcp_law_server.py"
      ]
    }
  }
}
```

Cesta k adresáři `data` musí být absolutní. Po uložení Claude Desktop restartujte; nástroje serveru `law` se objeví v nabídce nástrojů v okně konverzace.

- **Kontejner běží, jen když běží Claude Desktop.** Spustí se s aplikací a s ní skončí. Do prvního hledání zabírá asi 0,4 GB paměti, s načteným modelem 2,7 GB. Po 15 minutách bez hledání model uvolní (zůstane asi 1 GB) a další hledání ho za 2 s načte znovu.
- **`--pull never`**: když image chybí, Docker ho nebude hledat na Docker Hubu a server hned ohlásí chybu.
- **`--network none`**: server síť nepotřebuje, model je v image.
- **Aby Claude bez serveru neodpovídal z paměti:** když server nenaběhne, Claude Desktop ho v Settings → Developer označí jako nefunkční a jeho nástroje chybí. Konfigurace odpovědi bez nich zakázat neumí; pomůže instrukce v osobních preferencích (Settings → Profile) nebo v instrukcích projektu, například: „Na otázky o českém právu používej jen nástroje serveru law. Když nejsou dostupné, řekni to a neodpovídej z paměti.“

Pokud už běží server přes HTTP (`docker compose up -d law`), můžete se k němu připojit přes most [`mcp-remote`](https://www.npmjs.com/package/mcp-remote) (potřebuje Node.js). Claude Desktop a Open WebUI pak sdílejí jeden server a jeden model:

```json
{
  "mcpServers": {
    "law": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8765/mcp"]
    }
  }
}
```

Volba **Settings → Connectors → Add custom connector** v Claude Desktop a na claude.ai vyžaduje server dostupný z internetu přes HTTPS. Pro server na vlastním počítači použijte jeden z postupů výše.

### Claude Code

S běžícím serverem přes HTTP:

```bash
claude mcp add --transport http law http://localhost:8765/mcp
```

Bez běžícího serveru přes stdio (`--scope user` ho zpřístupní ve všech projektech):

```bash
claude mcp add --scope user law -- docker run -i --rm -v /absolutni/cesta/k/legal-mcp/data:/data legal-mcp:cpu python src/mcp_law_server.py
```

### Open WebUI

[Open WebUI](https://openwebui.com) (ověřeno na verzi 0.11.3) umí MCP přes Streamable HTTP bez dalších doplňků. K serveru se připojuje **backend Open WebUI**, ne prohlížeč, takže `localhost` v kontejneru Open WebUI ukazuje na kontejner samotný. Oba kontejnery proto musí sdílet síť Dockeru a server musí přijmout hlavičku `Host` se jménem, pod kterým ho Open WebUI volá (ochrana proti DNS rebinding přijímá jinak jen `localhost`).

1. **Zjistěte síť kontejneru Open WebUI:**

   ```bash
   docker inspect open-webui --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}'
   ```

2. **Připojte server do té sítě.** Vedle `compose.yaml` vytvořte `compose.override.yaml` (Compose ho načte automaticky a git ho ignoruje); `llm_default` nahraďte jménem sítě z kroku 1:

   ```yaml
   services:
     law:
       command: ["python", "src/mcp_law_server.py", "--transport", "streamable-http",
                 "--host", "0.0.0.0", "--port", "8765", "--allowed-host", "law:8765"]
       networks: [default, openwebui]

   networks:
     openwebui:
       name: llm_default
       external: true
   ```

   a server spusťte znovu:

   ```bash
   docker compose up -d law
   ```

3. **Přidejte server v Open WebUI.** Jako administrátor otevřete **Admin Panel → Settings → External Tools** a přidejte připojení (**+**):
   - typ **MCP (Streamable HTTP)**,
   - URL `http://law:8765/mcp`,
   - ověřování **None**,
   - ID a název např. `law`.

   Tlačítkem ověření připojení zkontrolujte, že se Open WebUI k serveru dostane, a připojení uložte.

4. **Zapněte nástroje u modelu.** Ve **Workspace → Models** u zvoleného modelu zaškrtněte v sekci **Tools** server `law`, nebo ho zapněte v konkrétní konverzaci tlačítkem nástrojů vedle pole pro zprávu. V **Advanced Params** modelu nastavte **Function Calling** na **Native**, pokud model volání nástrojů podporuje.

Doporučení pro Open WebUI:

- **Model musí umět volat nástroje.** Spolehlivě to zvládají velké modely (Claude, GPT, Gemini přes API); z místních modelů v Ollamě ty s podporou nástrojů (Qwen 3, Llama 3.1+, Mistral Small) a s dostatečným kontextem.
- **Kontext alespoň 16 tisíc tokenů.** Ustanovení i výsledky hledání bývají dlouhé (jedno ustanovení až 8 000 znaků). Ollama spouští modely s krátkým výchozím kontextem; v Open WebUI ho zvětšíte parametrem **num_ctx** v Advanced Params modelu.
- **Jména nástrojů mají předponu.** Open WebUI pojmenuje nástroje serveru MCP podle ID připojení: s ID `law` jsou to `law_search_law`, `law_get_provision`, `law_find_act` atd. Model, který zavolá holé `get_provision`, dostane chybu `Tool "get_provision" not found`.
- **Systémový prompt.** Open WebUI nemusí modelu předat instrukce serveru MCP. Pomůže krátký systémový prompt, který nástroje jmenuje i s předponou, například: „Na otázky o českém právu odpovídej jen z nástrojů law_… (law_search_law, law_get_provision, law_find_act, law_changes_since, law_provision_history). Předpis jmenuj citací (89/2012 Sb.) nebo zkratkou (OZ), ustanovení označením (§ 6). Ustanovení cituj z law_get_provision, nehledej ho z paměti. Kdy a kterou novelou se ustanovení změnilo, zjisti z law_provision_history; začátek účinnosti znění není den změny ustanovení. Dnešní den neodhaduj: pro dnešek nech datum prázdné.“

Popisky v rozhraní se mezi verzemi Open WebUI mění. Ve starších verzích bez nativní podpory MCP lze server zpřístupnit přes proxy [mcpo](https://github.com/open-webui/mcpo) jako server OpenAPI.

### Jiní klienti MCP

Každý klient, který umí MCP přes Streamable HTTP, se připojí na `http://localhost:8765/mcp` (z jiného počítače nebo kontejneru viz `--allowed-host` v [Konfiguraci](#konfigurace)). Klient se stdio spustí server příkazem `docker run -i --rm -v <data>:/data legal-mcp:cpu python src/mcp_law_server.py`, nebo bez Dockeru `uv run python src/mcp_law_server.py` s proměnnou `LAW_DB_PATH`.

## Vytvoření databáze

Databázi plní jeden příkaz, `src/law_update.py`. Prvotní naplnění i aktualizace jsou týž příkaz: nad prázdným adresářem databázi založí, nad existující ji doplní. Postupně:

1. **Stáhne dumpy e-Sbírky** 001, 002, 003, 004, 007 a 008 (2,3 GB) z [opendata.eselpoint.gov.cz](https://opendata.eselpoint.gov.cz/datove-sady-esbirka/). Stahuje jen dumpy, které se od minulého běhu změnily; přerušené stahování dosavadní dump nepoškodí.
2. **Vybere znění** v rozsahu (účinná dnes, budoucí a historii) a složí jejich text z uzlů a fragmentů (asi 8 min).
3. **Rozdělí znění na úseky** po paragrafech, článcích a přílohách a zapíše soubory chunků (asi 3 min).
4. **Sestaví katalog** všech aktů, novel, zrušení a změn ustanovení (asi 1 min).
5. **Načte předpisy EU** ze seznamu `eurlex_acts.toml` z Cellaru (metadata přes SPARQL, texty ve formátu Formex).
6. **Zaindexuje** vše do databáze: pro každý úsek textu spočítá vektor modelem bge-m3 (jen pro text, který databáze ještě nemá), uloží fulltextové termy a postaví indexy.

V Dockeru:

```bash
docker compose --profile gpu run --rm index-gpu     # na GPU (varianta cuda)
docker compose --profile update run --rm update     # na CPU (varianta cpu)
```

Další volby předáte za jméno služby, například:

```bash
docker compose --profile gpu run --rm index-gpu python src/law_update.py --work /data/esbirka --device cuda --history-from 2014-01-01
```

### Volby `law_update.py`

| Volba | Význam |
|---|---|
| `--work DIR` | Pracovní adresář s dumpy, úložištěm fragmentů, soubory chunků a katalogy (výchozí `esbirka`, v kontejneru `/data/esbirka`). |
| `--db DIR` | Adresář databáze (výchozí `LAW_DB_PATH`, v kontejneru `/data/law_db`). |
| `--device cuda` | Počítá vektory na GPU (zhruba dvacetkrát rychleji než CPU). |
| `--history-from DEN` | Začátek historie znění (výchozí 2020-01-01). |
| `--no-history` | Bez historie: jen znění účinná dnes a budoucí. |
| `--repealed-acts` | Do historie zařadí i předpisy zrušené do dneška. |
| `--no-download` | Nestahuje dumpy, použije ty v `<work>/dumps`. |
| `--no-eurlex` | Vynechá předpisy EU; ty, které databáze má, v ní zůstanou beze změny. |
| `--eurlex-acts SOUBOR` | Jiný seznam předpisů EU (čísla CELEX). |
| `--recreate` | Postaví databázi znovu od začátku. |
| `--allow-withdrawals N` | Povolí smazat až N znění, která e-Sbírka stáhla (pojistka proti neúplným datům). |

### Rozsah historie

Výchozí historie od 1. 1. 2020 je kompromis mezi užitkem a velikostí. Delší historie znamená víc znění, víc místa na disku a delší naplnění:

| Rozsah | Znění | Úseky textu | Databáze | Nové vektory proti „bez historie“ |
|---|---|---|---|---|
| Bez historie (`--no-history`) | 8 500 | 178 tis. | 3 GB | – |
| Od 2020 (výchozí) | 13 200 | 559 tis. | 9,2 GB | 34 tis. |
| Od 2014 | 16 200 | 811 tis. | asi 14 GB | asi 59 tis. |
| Od 2014 se zrušenými předpisy | 19 100 | 866 tis. | asi 15 GB | asi 88 tis. |
| Vše od roku 1918 | 23 400 | 1,32 mil. | asi 22 GB | asi 112 tis. |

- **Delší historii nebo zrušené předpisy** doplní další běh s novými volbami; vektory se spočítají jen pro text, který databáze ještě nemá.
- **Kratší historie** potřebuje `--recreate`: znění, která z rozsahu vypadnou, v databázi jinak zůstávají.
- **Volby historie zadávejte při každém běhu.** Rozsah se při každé aktualizaci vybírá znovu podle předaných voleb.

## Aktualizace

e-Sbírka vydává dumpy každou noc. Databázi stačí aktualizovat jednou za měsíc (nebo častěji, podle potřeby):

```bash
docker compose --profile update run --rm update
```

- **Odpovědi uvádějí stáří dat.** `get_provision` a `search_law` ke dni po posledním stažení dat připíší, k jakému dni data jsou a že novely vyhlášené později v nich nejsou. Bez aktualizace jsou tedy odpovědi k dnešku čím dál méně jisté.
- **Server běžet může.** Změny uvidí bez restartu. Restart (`docker compose restart law`) je potřeba jen po `--recreate` nebo po změně modelu.
- **Vektory se počítají jen pro nový text.** Nová konsolidovaná znění převezmou vektory nezměněných ustanovení z předchozích znění, takže aktualizace běží na CPU desítky minut, ne hodiny.
- **Minulá znění zůstávají.** Znění, jehož účinnost skončila, zůstane v databázi jako historie s datem konce účinnosti.
- **Znění stažená e-Sbírkou** se z databáze smažou. Pokud by jich podle dat mělo zmizet podezřele mnoho, aktualizace skončí chybou dřív, než cokoli změní (viz [Řešení problémů](#řešení-problémů)).

Pravidelné spouštění, například prvního dne v měsíci ve 3:00 (crontab uživatele, který smí spouštět Docker):

```cron
0 3 1 * *  cd /cesta/k/legal-mcp && docker compose --profile update run --rm update >> data/update.log 2>&1
```

Po aktualizaci kódu (`git pull`) sestavte image znovu (`docker build …` jako v Rychlém startu) a restartujte server. Pokud nová verze změní schéma databáze, server to oznámí a poradí databázi postavit znovu (`--recreate`); menší změny metadat převede aktualizace sama.

## Instalace bez Dockeru

Potřebujete Python 3.14 a [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra sentence-transformers --extra cpu    # torch jen pro CPU
uv sync --extra sentence-transformers --extra cuda   # torch s CUDA
```

Naplnění a aktualizace (model se při prvním spuštění stáhne z Hugging Face):

```bash
MALLOC_ARENA_MAX=8 uv run python src/law_update.py --work esbirka --db ./law_db --device cuda
```

`MALLOC_ARENA_MAX=8` (v image je nastavená) omezí počet paměťových arén glibc. Bez ní si indexer při zápisu tisíců znění drží uvolněnou paměť a naroste až na 20 GB.

Server přes stdio a přes HTTP:

```bash
LAW_DB_PATH=./law_db uv run python src/mcp_law_server.py
LAW_DB_PATH=./law_db uv run python src/mcp_law_server.py --transport streamable-http
```

Registrace v Claude Code nebo Claude Desktop přes stdio:

```json
{
  "mcpServers": {
    "law": {
      "command": "uv",
      "args": ["run", "--directory", "/absolutni/cesta/k/legal-mcp", "python", "src/mcp_law_server.py"],
      "env": { "LAW_DB_PATH": "/absolutni/cesta/k/legal-mcp/law_db" }
    }
  }
}
```

## Konfigurace

**Proměnné prostředí:**

| Proměnná | Výchozí | Význam |
|---|---|---|
| `LAW_DB_PATH` | `./law_db` (v image `/data/law_db`) | Adresář databáze. |
| `LAW_SEARCH` | `vector` | Způsob hledání: `vector` (podle smyslu), `fulltext` (podle slov, české skloňování se toleruje) nebo `hybrid` (obojí). Přebije ho volba `--search`. |
| `LAW_DEVICE` | zvolí knihovna | Zařízení modelu serveru (`cpu`, `cuda`). |
| `LAW_MODEL_IDLE_MINUTES` | `15` | Po kolika minutách bez hledání server uvolní model z paměti; další hledání ho načte znovu (asi 2 s). `0` model drží stále. Přebije ji volba `--model-idle-minutes`. |
| `LAW_DATA` | `./data` | Adresář hostitele, který `compose.yaml` připojí do `/data`. |
| `MALLOC_ARENA_MAX` | `8` v image | Počet paměťových arén glibc; omezuje paměť indexeru (viz [Instalace bez Dockeru](#instalace-bez-dockeru)). |

**Volby serveru** (`src/mcp_law_server.py`):

| Volba | Význam |
|---|---|
| `--transport stdio\|streamable-http\|sse` | Transport MCP (výchozí `stdio`; image spouští `streamable-http`). |
| `--host`, `--port` | Adresa a port HTTP (výchozí `127.0.0.1:8765`, v image `0.0.0.0:8765`). |
| `--allowed-host HOST[:PORT]` | Další hlavička `Host`, kterou server přijme vedle `localhost`, `127.0.0.1` a `[::1]`; opakovatelná. Potřeba, když se k serveru připojuje jiný kontejner nebo počítač pod jiným jménem. |
| `--search` | Způsob hledání jako `LAW_SEARCH`. |
| `--model-idle-minutes` | Uvolnění modelu po nečinnosti jako `LAW_MODEL_IDLE_MINUTES`. |

**Soubory, které můžete upravit:**

- [`eurlex_acts.toml`](eurlex_acts.toml): seznam předpisů EU podle čísla CELEX. Předpis vyřazený ze seznamu se při další aktualizaci z databáze smaže.
- [`aliases.toml`](aliases.toml): zkratky a ustálené názvy předpisů (`"cz/sb/2012/89" = ["OZ", "NOZ", "občanský zákoník"]`). Projeví se další aktualizací.
- [`corrections/`](corrections): opravy chyb ve zdrojových datech e-Sbírky po předpisech.

Image tyto soubory obsahuje. Upravené verze se v Dockeru projeví po novém sestavení image.

**Bezpečnost.** Server nemá ověřování. `compose.yaml` proto váže port jen na `127.0.0.1` a server přijímá jen hlavičky `Host` místních jmen a jmen z `--allowed-host`. Pokud ho zpřístupníte v síti, dejte před něj reverzní proxy s ověřováním.

## Řešení problémů

| Příznak | Příčina a řešení |
|---|---|
| Nástroj odpoví „Chyba inicializace: …databáze…“ | Databáze chybí, je prázdná nebo ve starém schématu. Naplňte ji (`law_update.py`), po změně schématu s `--recreate`. |
| Nástroj `provision_history` nebo `provision_references` radí spustit `law_update.py` | Databáze vznikla starší verzí. Běžná aktualizace metadata doplní. |
| Klient dostane HTTP 421 Misdirected Request | Server odmítl hlavičku `Host`. Přidejte jméno, pod kterým ho klient volá, volbou `--allowed-host jméno:8765`. |
| Open WebUI se k `http://localhost:8765/mcp` nepřipojí | `localhost` v kontejneru Open WebUI je kontejner sám. Viz [Open WebUI](#open-webui). |
| Aktualizace skončí chybou `ImplausibleCatalogError` | Podle dat by zmizelo podezřele mnoho znění (víc než 10 a víc než 5 % historie). Zkontrolujte, zda se dumpy stáhly celé. Pokud e-Sbírka znění opravdu stáhla, spusťte aktualizaci s `--allow-withdrawals N` (počet uvádí hláška). |
| Stahování dumpu skončí chybou | Server e-Sbírky občas přeruší přenos. Spusťte aktualizaci znovu; dosavadní dumpy zůstanou. |
| První hledání trvá několik sekund | Server načítá model až při prvním hledání a po 15 minutách bez hledání ho uvolní; další dotazy trvají desetiny sekundy. |
| Hledání nenajde starší znění | Databáze má historii jen od `--history-from` (výchozí 2020). `get_provision` k dřívějšímu dni vypíše znění, která databáze má. |

## Pro vývojáře

- Architektura, moduly a pravidla vývoje (TDD, SOLID, typy): [`CLAUDE.md`](CLAUDE.md).
- Rozhodnutí, měření, otevřené otázky a úkoly: [`docs/esbirka-integration.md`](docs/esbirka-integration.md).
- Vyhodnocení embedding modelů a způsobů hledání: [`evaluation/README.md`](evaluation/README.md).

```bash
uv sync
uv run pytest                      # testy, bez sítě
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Větev `legacy` (tag `v0.1.0`) obsahuje původní verzi nad soubory `.docx` a Ollamou.

## Licence dat

- **e-Sbírka:** otevřená data Ministerstva vnitra ČR; podle podmínek užití v Národním katalogu otevřených dat neobsahují autorská díla ani chráněnou databázi a katalog je vede jako [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
- **EUR-Lex:** © Evropská unie, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Server u každého předpisu EU uvádí zdroj; text je převeden z formátu Formex a rozdělen na jednotky.
- **Model** [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3): licence MIT.
