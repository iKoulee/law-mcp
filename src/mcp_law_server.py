"""
MCP server — vyhledávání v právních předpisech zaindexovaných z e-Sbírky (Sbírka zákonů,
Sbírka mezinárodních smluv) a z EUR-Lexu (vybrané předpisy EU).

Vystavuje klientům MCP nástroje:
  - search_law(query, top_k, act, date)     — hledání ve zněních účinných ke dni
  - get_provision(act, unit, date)          — celé ustanovení (§, článek, příloha…)
  - find_act(query, date)                   — dohledání aktu citací, zkratkou nebo názvem
  - act_structure(act, date, heading)       — členění aktu na části, hlavy, díly…
  - changes_since(since, act, until)        — znění, která mezi dny nabyla účinnosti
  - provision_history(act, unit)            — novely, které měnily jedno ustanovení
  - provision_references(act, unit, direction, date)
                                            — na co ustanovení odkazuje a co na ně
  - database_info()                         — co databáze obsahuje a k jakému dni

Konfigurace (proměnné prostředí):
  LAW_DB_PATH     Cesta k databázi (výchozí: ./law_db)
  OLLAMA_HOST     URL Ollama API pro databázi postavenou přes Ollamu
                  (výchozí: http://localhost:11434)
  LAW_DEVICE      Zařízení modelu v procesu, např. cpu nebo cuda (výchozí: zvolí knihovna)
  LAW_SEARCH      Způsob hledání (výchozí: vector); přebije ho volba --search
  LAW_MODEL_IDLE_MINUTES
                  Po kolika minutách bez hledání se model uvolní z paměti (výchozí: 15,
                  0 = nikdy); přebije ho volba --model-idle-minutes

Dotazy se vektorizují modelem, kterým databáze vznikla (podle jejího manifestu).
Databázi bez manifestu (ze staršího `.docx` pipeline) server nečte; tu obsluhuje
větev `legacy` (v0.1.0).

Spuštění:
  python mcp_law_server.py                                  # stdio (pro Claude Code)
  python mcp_law_server.py --transport streamable-http      # HTTP na 127.0.0.1:8765/mcp
  python mcp_law_server.py --transport streamable-http --host 0.0.0.0 --allowed-host law:8765
                           # v kontejneru: všechna rozhraní, místní jména a law:8765

Registrace v Claude Code (~/.claude.json nebo .claude/settings.json):
  {
    "mcpServers": {
      "law": {
        "command": "python",
        "args": ["/cesta/k/mcp_law_server.py"],
        "env": {
          "LAW_DB_PATH": "/cesta/k/law_db"
        }
      }
    }
  }
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import lancedb
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

import embedding_backends
from act_lookup import AmbiguousActError, UnknownActError
from chunk_table import ChunkTable
from embedding import EmbeddingBackendError
from embedding_backends import BackendSettings
from idle_embedder import IdleRelease, IdleReleasingEmbedder, ThreadScheduler, release_freed_memory
from law_library import (
    ActOutsideDatabaseError,
    LawLibrary,
    NoEffectiveVersionError,
    ReferenceDirection,
)
from law_model import Manifest
from law_presentation import (
    RESULT_SEPARATOR,
    AnswerDay,
    czech_date,
    format_act_changes,
    format_act_outside_database,
    format_acts,
    format_ambiguous_act,
    format_missing_version,
    format_new_versions,
    format_overview,
    format_provision,
    format_provision_history,
    format_references,
    format_search,
    format_structure,
    format_unknown_act,
)
from law_search import (
    DEFAULT_SEARCH_METHOD,
    SEARCH_METHODS,
    IncompatibleIndexError,
    SearchMethod,
    SearchResources,
)
from metadata_store import (
    METADATA_FILE_NAME,
    MissingManifestError,
    OutdatedManifestError,
    OutdatedMetadataError,
    SqliteMetadataStore,
)
from unit_label import UnitLabelError

__all__ = ["RESULT_SEPARATOR"]

DB_PATH = Path(os.getenv("LAW_DB_PATH", "./law_db"))
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
DEVICE = os.getenv("LAW_DEVICE")
SEARCH_METHOD = os.getenv("LAW_SEARCH", DEFAULT_SEARCH_METHOD)
# Model pro dotazy zabírá asi 2 GB; po tolika minutách bez hledání se uvolní (0 = nikdy).
DEFAULT_MODEL_IDLE_MINUTES = 15
MODEL_IDLE_MINUTES = int(os.getenv("LAW_MODEL_IDLE_MINUTES", str(DEFAULT_MODEL_IDLE_MINUTES)))
TABLE_NAME = "law_chunks"
# Server běží dlouho a tabulku mezitím přepisuje aktualizace z jiného procesu. Bez kontroly
# by zůstal u verze z otevření, jejíž soubory indexer při úklidu starých verzí smaže.
READ_CONSISTENCY_INTERVAL = datetime.timedelta(0)

# Transporty po HTTP; port a host čte uvicorn z nastavení serveru, `FastMCP.run()` je nepřijímá.
HTTP_TRANSPORTS = ("sse", "streamable-http")
DEFAULT_PORT = 8765
DEFAULT_HOST = "127.0.0.1"

DEFAULT_RESULTS = 5
MAX_RESULTS = 20
INITIALIZATION_ERROR = "Chyba inicializace: "
SEARCH_ERROR = "Chyba vyhledávání: "
_REBUILD_ADVICE = "Postav ji znovu: indexer.py <chunk soubory> --db {path} --recreate"


class UnavailableDatabaseError(RuntimeError):
    """Databázi nejde otevřít: chybí, nebo vznikla způsobem, který server nečte."""


class InvalidRequestError(ValueError):
    """Argument nástroje nedává smysl; zpráva říká, jak ho zadat."""


def today() -> datetime.date:
    """Dnešní den; testy ho nahrazují pevným."""
    return datetime.date.today()


# ---------------------------------------------------------------------------
# Otevření databáze (kompoziční kořen)
# ---------------------------------------------------------------------------

_library: LawLibrary | None = None


def _get_library() -> LawLibrary:
    """Databáze se otevře až při prvním volání nástroje; nepovedené otevření se zkusí znovu."""
    global _library

    if _library is None:
        settings = BackendSettings(ollama_host=OLLAMA_HOST, device=DEVICE)
        _library = open_library(DB_PATH, settings, SEARCH_METHOD, idle_release(MODEL_IDLE_MINUTES))
    return _library


def idle_release(idle_minutes: int) -> IdleRelease | None:
    """Uvolnění modelu po `idle_minutes` minutách bez hledání; při nule zůstane model načtený."""
    if idle_minutes == 0:
        return None
    return IdleRelease(
        after=datetime.timedelta(minutes=idle_minutes),
        scheduler=ThreadScheduler(),
        release_memory=release_freed_memory,
    )


def open_library(
    db_path: Path,
    settings: BackendSettings,
    search_method: str,
    model_release: IdleRelease | None = None,
) -> LawLibrary:
    """Metadata, tabulka chunků a způsob hledání databáze v `db_path`.

    S `model_release` se model pro dotazy po nečinnosti uvolní a při dalším hledání načte znovu.
    """
    if not db_path.exists():
        raise UnavailableDatabaseError(
            f"Databáze {db_path} neexistuje. Postav ji nejdřív: indexer.py <chunk soubory> "
            f"--db {db_path}"
        )
    store = SqliteMetadataStore(db_path / METADATA_FILE_NAME)
    manifest = _manifest(store, db_path)
    table = _open_table(db_path)
    embedder = IdleReleasingEmbedder(
        lambda: embedding_backends.reopen(manifest.embedding, settings), model_release
    )
    resources = SearchResources(table=table, embedder=embedder, analyzer=manifest.analyzer)
    search = _search_method(search_method, resources, db_path)
    return LawLibrary(catalog=store, chunks=ChunkTable(table), search=search)


def _manifest(store: SqliteMetadataStore, db_path: Path) -> Manifest:
    rebuild = _REBUILD_ADVICE.format(path=db_path)
    try:
        return store.manifest()
    except MissingManifestError as error:
        raise UnavailableDatabaseError(
            f"Databáze {db_path} nemá manifest: vznikla starším indexerem, který neukládal "
            f"model ani znění. {rebuild}"
        ) from error
    except OutdatedManifestError as error:
        raise UnavailableDatabaseError(f"{error} {rebuild}") from error


def _open_table(db_path: Path) -> Any:
    database = lancedb.connect(str(db_path), read_consistency_interval=READ_CONSISTENCY_INTERVAL)
    if TABLE_NAME not in database.table_names():
        raise UnavailableDatabaseError(
            f"Tabulka {TABLE_NAME} v {db_path} neexistuje. {_REBUILD_ADVICE.format(path=db_path)}"
        )
    return database.open_table(TABLE_NAME)


def _search_method(name: str, resources: SearchResources, db_path: Path) -> SearchMethod:
    if name not in SEARCH_METHODS:
        known = ", ".join(SEARCH_METHODS)
        raise UnavailableDatabaseError(f"Neznámý způsob hledání {name!r}, známé jsou: {known}.")
    try:
        return SEARCH_METHODS[name](resources)
    except IncompatibleIndexError as error:
        raise UnavailableDatabaseError(f"{error} {_REBUILD_ADVICE.format(path=db_path)}") from error


# ---------------------------------------------------------------------------
# Hranice nástrojů: argumenty a chyby
# ---------------------------------------------------------------------------


def _answer(compute: Callable[[], str]) -> str:
    """Odpověď nástroje; chyby, které umí čtenář napravit, převede na zprávu."""
    try:
        return compute()
    except UnavailableDatabaseError as error:
        return f"{INITIALIZATION_ERROR}{error}"
    except (InvalidRequestError, UnitLabelError, OutdatedMetadataError) as error:
        return str(error)
    except UnknownActError as error:
        return format_unknown_act(error)
    except AmbiguousActError as error:
        return format_ambiguous_act(error)
    except ActOutsideDatabaseError as error:
        return format_act_outside_database(error)
    except NoEffectiveVersionError as error:
        return format_missing_version(error)
    except EmbeddingBackendError as error:
        return f"{SEARCH_ERROR}{error}"


def _day(text: str) -> datetime.date:
    """Den zadaný jako RRRR-MM-DD; prázdný řetězec je dnešek."""
    if not text.strip():
        return today()
    try:
        return datetime.date.fromisoformat(text.strip())
    except ValueError as error:
        raise InvalidRequestError(
            f"Neplatné datum „{text}“: zadej ho jako RRRR-MM-DD, např. {today().isoformat()}."
        ) from error


def _answer_day(library: LawLibrary, day: datetime.date) -> AnswerDay:
    return AnswerDay(day, today(), library.data_dates())


def _required_day(text: str) -> datetime.date:
    if not text.strip():
        raise InvalidRequestError("Zadej den jako RRRR-MM-DD.")
    return _day(text)


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="law",
    instructions=(
        "Nástroje pro české právní předpisy ze Sbírky zákonů (e-Sbírka) a vybrané předpisy "
        "EU v češtině (EUR-Lex). Akt jmenuj citací (89/2012 Sb., nařízení (EU) 2016/679), "
        "zkratkou (OZ, GDPR) nebo ho najdi nástrojem find_act. Bez data platí znění účinné "
        "dnes; datum (RRRR-MM-DD) vybere znění účinné k jinému dni. Dnešní den neodhaduj: "
        "pro dnešek nech datum prázdné. search_law hledá podle "
        "smyslu otázky (piš otázku, ne heslo, a s předpisem, víš-li ho), get_provision "
        "vrátí celé ustanovení, act_structure členění aktu, changes_since znění, která "
        "mezi dny nabyla účinnosti, provision_history novely, které měnily jedno "
        "ustanovení, provision_references, na co ustanovení odkazuje a co odkazuje na ně. "
        "Začátek účinnosti znění není den změny ustanovení: kdy a jak se ustanovení "
        "měnilo, zjisti z provision_history. "
        "U předpisů EU je závazný jen text v Úředním věstníku EU; odpovědi to připomínají. "
        "U předpisu EU vstup v platnost není den, od kterého se použije: řádek "
        "„Použitelnost“ uvádí, od kdy se akt nebo jeho části použijí."
    ),
)


@mcp.tool()
def search_law(query: str, top_k: int = DEFAULT_RESULTS, act: str = "", date: str = "") -> str:
    """
    Najdi ustanovení zákonů, která nejlépe odpovídají dotazu.

    Hledá podle smyslu, ne podle slov, a jen ve zněních účinných k danému dni.
    Dotaz piš jako otázku nebo popis toho, co ustanovení upravuje, slovy, jakými
    by to řekl zákon: „Kdy se osoba povinná k dani stane plátcem DPH?“, ne heslo
    „limit obratu DPH“. Heslo najde spíš text, který jeho slova opakuje
    (formuláře, pokyny), než ustanovení, které věc upravuje.
    Víš-li, ve kterém předpisu hledat, zadej act; hledání ve všech předpisech
    vrátí i předpisy, které se věci jen dotýkají.
    Neodpovídají-li výsledky otázce, hledej znovu jinou formulací nebo v jiném
    předpisu; ustanovení, které znáš, vrátí get_provision. Rozdělené ustanovení
    vrací hledání po částech; celé ho vrátí get_provision.

    Args:
        query: Otázka nebo popis obsahu ustanovení přirozeným jazykem (česky).
        top_k: Počet výsledků (výchozí 5, nejvýš 20).
        act: Hledej jen v jednom aktu: citace (89/2012 Sb., nařízení (EU) 2016/679),
             zkratka (OZ, GDPR) nebo identifikátor (cz/sb/2012/89, eu/reg/2016/679).
             Prázdný = ve všech aktech.
        date: Den účinnosti jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
    """
    return _answer(lambda: _search(query, top_k, act, date))


def _search(query: str, top_k: int, act: str, date: str) -> str:
    day = _day(date)
    limit = min(max(1, top_k), MAX_RESULTS)
    library = _get_library()
    result = library.search(query, day, limit, act_reference=act.strip() or None)
    return format_search(query, _answer_day(library, day), result)


@mcp.tool()
def get_provision(act: str, unit: str, date: str = "") -> str:
    """
    Vrať celé ustanovení aktu ve znění účinném k danému dni.

    „Znění účinné od … do …“ je účinnost znění celého předpisu, ne jen tohoto ustanovení:
    neznamená, že se ustanovení ten den změnilo. Kdy a kterou novelou se ustanovení
    změnilo, uvádí řádek „Poslední změna jednotky“ a všechny změny vrátí provision_history;
    na ten se ptej, kdykoli otázka zní, kdy nebo jak se ustanovení měnilo.

    Args:
        act: Citace (89/2012 Sb., nařízení (EU) 2016/679), zkratka (OZ, GDPR),
             identifikátor (cz/sb/2012/89, eu/reg/2016/679) nebo číslo CELEX (32016R0679).
        unit: Označení jednotky: "§ 2079", "2079", "čl. 5", "příloha č. 2", "příloha I",
              "bod 12 odůvodnění" (odůvodnění předpisu EU), "bod 1.1.3" (bod kapitoly
              přepravních řádů ADR, RID, ADN), "preambule", "celý text"
              (sdělení, smlouva nebo starý předpis bez paragrafů, článků a příloh).
        date: Den účinnosti jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
    """
    return _answer(lambda: _provision(act, unit, date))


def _provision(act: str, unit: str, date: str) -> str:
    day = _day(date)
    library = _get_library()
    provision = library.provision(act, unit, day)
    return format_provision(provision, unit, _answer_day(library, day))


@mcp.tool()
def find_act(query: str, date: str = "") -> str:
    """
    Najdi akty podle citace, zkratky nebo slov z názvu.

    Ke každému aktu v databázi uvede znění účinné k danému dni. Zvlášť vypíše další
    akty katalogů e-Sbírky a EUR-Lexu, jejichž text databáze nemá (novely, zrušené
    a jiné akty).

    Args:
        query: Např. "89/2012 Sb.", "OZ", "zákoník práce", "obchodních korporacích",
               "(EU) 2024/1183", "GDPR", "32014R0910".
        date: Den účinnosti jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
    """
    return _answer(lambda: _find_act(query, date))


def _find_act(query: str, date: str) -> str:
    day = _day(date)
    return format_acts(query, day, _get_library().find_acts(query, day))


@mcp.tool()
def act_structure(act: str, date: str = "", heading: str = "") -> str:
    """
    Ukaž členění aktu (části, hlavy, díly, oddíly; u předpisů EU kapitoly a oddíly)
    s rozsahem paragrafů nebo článků.

    Args:
        act: Citace (89/2012 Sb., nařízení (EU) 2016/679), zkratka (OZ, GDPR) nebo
             identifikátor (cz/sb/2012/89, eu/reg/2016/679).
        date: Den účinnosti jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
        heading: Jen prvky, jejichž označení nebo nadpis obsahuje tato slova
                 (např. "koupě"), i s nadřazenými prvky. Prázdný = celé členění.
    """
    return _answer(lambda: _structure(act, date, heading))


def _structure(act: str, date: str, heading: str) -> str:
    return format_structure(_get_library().structure(act, _day(date), heading))


@mcp.tool()
def changes_since(since: str, act: str = "", until: str = "") -> str:
    """
    Co se změnilo mezi dvěma dny.

    S aktem vypíše jeho znění, která mezitím nabyla účinnosti, s novelami, ze kterých
    vznikla, a ustanovení, která se mezi zněními účinnými k oběma dnům liší. Bez aktu vypíše všechna znění v databázi,
    která v tom období nabyla účinnosti.

    Args:
        since: Počáteční den jako RRRR-MM-DD.
        act: Citace (89/2012 Sb., nařízení (EU) 2016/679), zkratka (OZ, GDPR) nebo
             identifikátor. Prázdný = všechny akty.
        until: Konečný den jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
    """
    return _answer(lambda: _changes(since, act, until))


def _changes(since: str, act: str, until: str) -> str:
    start, end = _required_day(since), _day(until)
    if start > end:
        raise InvalidRequestError(
            f"Počáteční den {czech_date(start.isoformat())} je po konečném dni "
            f"{czech_date(end.isoformat())}."
        )
    library = _get_library()
    if act.strip():
        return format_act_changes(library.act_changes(act, start, end), start, end)
    return format_new_versions(library.new_versions(start, end), start, end)


@mcp.tool()
def provision_references(
    act: str, unit: str = "", direction: str = "outgoing", date: str = ""
) -> str:
    """
    Vrať odkazy jednoho ustanovení: na která ustanovení a předpisy odkazuje (outgoing),
    nebo která ustanovení ve zněních účinných ke dni odkazují na ně (incoming), včetně
    ustanovení, která předpis jmenují jako prováděcí. Odkazy vede jen e-Sbírka.

    Args:
        act: Citace (89/2012 Sb.), zkratka (OZ) nebo identifikátor (cz/sb/2012/89).
        unit: Označení jednotky: "§ 2079", "čl. 5", "příloha č. 2". U směru incoming
              prázdné = odkazy na předpis jako celek (např. na prováděcí vyhlášku).
        direction: "outgoing" (výchozí) = odkazy z ustanovení, "incoming" = odkazy na ně.
        date: Den účinnosti jako RRRR-MM-DD. Prázdný = dnes; dnešní den neodhaduj.
    """
    return _answer(lambda: _provision_references(act, unit, direction, date))


def _provision_references(act: str, unit: str, direction: str, date: str) -> str:
    day = _day(date)
    found = _get_library().references(act, unit, day, _direction(direction))
    return format_references(found, day)


def _direction(text: str) -> ReferenceDirection:
    try:
        return ReferenceDirection(text.strip().lower())
    except ValueError as error:
        raise InvalidRequestError(
            f"Neplatný směr „{text}“: zadej outgoing (na co ustanovení odkazuje) "
            "nebo incoming (co odkazuje na ně)."
        ) from error


@mcp.tool()
def provision_history(act: str, unit: str) -> str:
    """
    Vrať historii změn jednoho ustanovení: kdy a kterou novelou bylo vloženo, změněno,
    opraveno nebo zrušeno, od nejnovější změny, i změny, které ještě nenabyly účinnosti.

    Args:
        act: Citace (89/2012 Sb.), zkratka (OZ) nebo identifikátor (cz/sb/2012/89).
        unit: Označení jednotky: "§ 2079", "čl. 5", "příloha č. 2".
    """
    return _answer(lambda: _provision_history(act, unit))


def _provision_history(act: str, unit: str) -> str:
    return format_provision_history(_get_library().provision_history(act, unit), unit)


@mcp.tool()
def database_info() -> str:
    """
    Řekni, kolik aktů a znění databáze obsahuje a k jakému dni jsou data každého zdroje
    (e-Sbírka, EUR-Lex) aktuální.
    """
    return _answer(lambda: format_overview(_get_library().overview(), SEARCH_METHOD))


# ---------------------------------------------------------------------------
# Spuštění
# ---------------------------------------------------------------------------


def main(arguments: list[str] | None = None) -> None:
    """Spustí MCP server s transportem a způsobem hledání zvoleným na příkazové řádce."""
    global SEARCH_METHOD, MODEL_IDLE_MINUTES

    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=["stdio", *HTTP_TRANSPORTS], default="stdio")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"Port HTTP (výchozí: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Adresa, na které HTTP poslouchá (výchozí: {DEFAULT_HOST}; v kontejneru 0.0.0.0)",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        default=[],
        metavar="HOST[:PORT]",
        help=(
            "Hlavička Host, kterou server přijme vedle místních jmen (opakovatelné; "
            "PORT * přijme kterýkoli port)"
        ),
    )
    parser.add_argument("--search", choices=sorted(SEARCH_METHODS), default=SEARCH_METHOD)
    parser.add_argument(
        "--model-idle-minutes",
        type=_idle_minutes,
        default=MODEL_IDLE_MINUTES,
        metavar="MINUTY",
        help=(
            "Po kolika minutách bez hledání se model uvolní z paměti; další hledání ho načte "
            f"znovu (výchozí: {MODEL_IDLE_MINUTES}, 0 = nikdy)"
        ),
    )
    options = parser.parse_args(arguments)
    SEARCH_METHOD = options.search
    MODEL_IDLE_MINUTES = options.model_idle_minutes

    print(
        f"Spouštím MCP law server\n"
        f"  DB: {DB_PATH}\n"
        f"  Hledání: {SEARCH_METHOD}\n"
        f"  Transport: {options.transport}",
        file=sys.stderr,
    )

    if options.transport in HTTP_TRANSPORTS:
        mcp.settings.port = options.port
        mcp.settings.host = options.host
        mcp.settings.transport_security = _allowing(options.allowed_host)
    mcp.run(transport=options.transport)


def _idle_minutes(text: str) -> int:
    minutes = int(text)
    if minutes < 0:
        raise argparse.ArgumentTypeError("počet minut nesmí být záporný")
    return minutes


def _allowing(hosts: list[str]) -> TransportSecuritySettings:
    """Ochrana proti DNS rebinding s místními jmény (z konstrukce serveru) a s `hosts`.

    FastMCP ji zapne jen pro host zadaný při konstrukci; server poslouchající na všech
    rozhraních (v kontejneru) ji tak drží dál a přijme navíc jen jména, která dostal.
    """
    local = mcp.settings.transport_security or TransportSecuritySettings()
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[*local.allowed_hosts, *hosts],
        allowed_origins=[*local.allowed_origins, *(f"http://{host}" for host in hosts)],
    )


if __name__ == "__main__":
    main()
