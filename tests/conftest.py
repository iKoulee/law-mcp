"""Sdílené fixtures: zákaz sítě, náhrada SPARQL endpointu nahranými odpověďmi a náhrady modelu."""

from __future__ import annotations

import email.message
import email.utils
import hashlib
import io
import json
import re
import socket
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Protocol, cast

import numpy as np
import numpy.typing as npt
import ollama
import pytest

from chunk_file import ChunkFile, ChunkRecord, write_chunk_file
from embedding import EmbeddingModel, EmbeddingProfile, Encoding, PrefixingEmbedder
from esbirka_catalog import EsbirkaCatalog
from esbirka_model import Fragment, HierKey, Version, act_version
from fulltext_analysis import search_terms
from law_model import Act, ActVersion
from metadata_migrations import Migration
from sparql_client import Row, rows_from_results

FIXTURES = Path(__file__).parent / "fixtures"
SPARQL_FIXTURES = FIXTURES / "sparql"
CHUNK_FIXTURES = FIXTURES / "chunks"
FORMEX_FIXTURES = FIXTURES / "formex"
DUMP_FIXTURES = FIXTURES / "dumps"

FAKE_DIMENSIONS = 8

CITATION_QUERY = "s:citace-právního-aktu"
VERSIONS_QUERY = "s:má-znění"
FRAGMENTS_QUERY = "s:má-fragment-znění"

OZ = "sb/2012/89"
OZ_IRI = "https://opendata.eselpoint.gov.cz/esel-esb/eli/cz/sb/2012/89"
OZ_2026 = Version(iri=f"{OZ_IRI}/2026-01-01", valid_from="2026-01-01", valid_to="2026-12-31")
TODAY = date(2026, 11, 27)
OZ_ACT = Act(
    act_id="cz/sb/2012/89",
    source_system="esbirka",
    source_key=OZ,
    source_iri=OZ_IRI,
    jurisdiction="cz",
    collection="sb",
    year=2012,
    number="89",
    citation="89/2012 Sb.",
    title="Zákon občanský zákoník",
)
OZ_ACT_VERSION: ActVersion = act_version(OZ_2026, TODAY)


def create_table_migration(name: str) -> Migration:
    """Krok migrace metadat, který založí prázdnou tabulku `name`."""

    def step(connection: sqlite3.Connection) -> None:
        connection.execute(f"CREATE TABLE {name} (value TEXT) STRICT")

    return step


def table_names(path: Path) -> list[str]:
    """Tabulky souboru SQLite podle abecedy."""
    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
    return [name for (name,) in rows]


def hier_key(hierarchy: str) -> HierKey:
    return tuple((int(level),) for level in hierarchy.strip("/").split("/") if level)


def fragment(
    hierarchy: str,
    kind: str,
    text: str = "",
    *,
    fragment_id: int = 0,
    path: str | None = None,
    footnote_refs: tuple[str, ...] = (),
    header_lines: int = 0,
) -> Fragment:
    """Ručně postavený fragment pro testy skládání.

    Bez zadané cesty dostane cestu odvozenou z hierarchie, protože cesta uzlu
    je ve znění jedinečná a identifikuje chunk.
    """
    return Fragment(
        path=path if path is not None else f"/uzel{hierarchy.rstrip('/')}",
        key=hier_key(hierarchy),
        kind=kind,
        fragment_id=fragment_id,
        citation="",
        text=text,
        footnote_refs=footnote_refs,
        header_lines=header_lines,
    )


class FakeEndpoint:
    """Náhrada HTTP SPARQL endpointu pro testy `HttpSparqlClient`."""

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self._responses: list[tuple[str, bytes]] = []

    def respond(self, marker: str, payload: bytes) -> None:
        """Na dotaz obsahující `marker` odpoví daným tělem."""
        self._responses.insert(0, (marker, payload))

    def respond_with_rows(self, marker: str, rows: list[dict[str, str]]) -> None:
        bindings = [
            {name: {"type": "literal", "value": value} for name, value in row.items()}
            for row in rows
        ]
        self.respond(marker, json.dumps({"results": {"bindings": bindings}}).encode())

    @property
    def queries(self) -> list[str]:
        return [
            urllib.parse.parse_qs(cast(bytes, request.data).decode())["query"][0]
            for request in self.requests
        ]

    def urlopen(self, request: urllib.request.Request, timeout: float | None = None) -> io.BytesIO:
        self.requests.append(request)
        query = self.queries[-1]
        for marker, payload in self._responses:
            if marker in query:
                return io.BytesIO(payload)
        raise AssertionError(f"Nečekaný SPARQL dotaz: {query}")


DUMP_PUBLISHED_AT = datetime(2026, 12, 8, 2, 30, tzinfo=UTC)


class FakeHttpResponse(io.BytesIO):
    """Odpověď s tělem a hlavičkami, jak ji vrací `urllib.request.urlopen`."""

    def __init__(self, payload: bytes, headers: Mapping[str, str]) -> None:
        super().__init__(payload)
        self.headers = email.message.Message()
        for name, value in headers.items():
            self.headers[name] = value


@dataclass(frozen=True)
class PublishedDump:
    payload: bytes
    last_modified: datetime
    content_length: int


class FakeDumpServer:
    """Náhrada serveru s hromadnými dumpy e-Sbírky.

    Na podmíněný požadavek (`If-Modified-Since`) o dump, který se od té doby nezměnil,
    odpoví 304 jako skutečný server; neznámý dump je 404.
    """

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self._dumps: dict[str, PublishedDump] = {}

    def publish(
        self,
        name: str,
        payload: bytes,
        last_modified: datetime = DUMP_PUBLISHED_AT,
        content_length: int | None = None,
    ) -> None:
        """Vystaví dump; `content_length` jiná než délka těla napodobí přerušený přenos."""
        length = len(payload) if content_length is None else content_length
        self._dumps[name] = PublishedDump(payload, last_modified, length)

    def urlopen(
        self, request: urllib.request.Request, timeout: float | None = None
    ) -> FakeHttpResponse:
        self.requests.append(request)
        name = request.full_url.rsplit("/", 1)[-1]
        if name not in self._dumps:
            raise urllib.error.HTTPError(
                request.full_url, 404, "Not Found", email.message.Message(), None
            )
        dump = self._dumps[name]
        since = request.get_header("If-modified-since")
        if since is not None and dump.last_modified <= email.utils.parsedate_to_datetime(since):
            raise urllib.error.HTTPError(
                request.full_url, 304, "Not Modified", email.message.Message(), None
            )
        headers = {
            "Content-Length": str(dump.content_length),
            "Last-Modified": email.utils.format_datetime(dump.last_modified, usegmt=True),
        }
        return FakeHttpResponse(dump.payload, headers)

    @property
    def requested(self) -> list[str]:
        return [request.full_url for request in self.requests]


@pytest.fixture
def dump_server() -> FakeDumpServer:
    return FakeDumpServer()


def formex_zip(target: Path, files: Mapping[str, bytes]) -> Path:
    """Balík Formexu se soubory v daném pořadí (pořadí v zipu nemusí být pořadí dokumentu)."""
    with zipfile.ZipFile(target, "w") as package:
        for name, content in files.items():
            package.writestr(name, content)
    return target


def formex_fixture(name: str) -> dict[str, bytes]:
    """Soubory výřezu balíku z `tests/fixtures/formex/<name>/` podle jména."""
    return {path.name: path.read_bytes() for path in sorted((FORMEX_FIXTURES / name).glob("*.xml"))}


class FakeCellar:
    """Náhrada Cellaru pro stahování balíků Formexu podle čísla CELEX.

    Pamatuje si požadavky i s hlavičkami; dokument bez vystaveného balíku je 404
    jako u skutečného Cellaru (neznámé CELEX i chybějící český Formex), dokument
    bez českého jazykového znění 406.
    """

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self._packages: dict[str, bytes] = {}
        self._without_czech: set[str] = set()

    def publish(self, celex: str, package: bytes) -> None:
        self._packages[celex] = package

    def publish_without_czech(self, celex: str) -> None:
        self._without_czech.add(celex)

    def urlopen(
        self, request: urllib.request.Request, timeout: float | None = None
    ) -> FakeHttpResponse:
        self.requests.append(request)
        celex = request.full_url.rsplit("/", 1)[-1]
        if celex in self._without_czech:
            raise urllib.error.HTTPError(
                request.full_url, 406, "Not Acceptable", email.message.Message(), None
            )
        if celex not in self._packages:
            raise urllib.error.HTTPError(
                request.full_url, 404, "Not Found", email.message.Message(), None
            )
        # Skutečný Cellar balík posílá bez Content-Length.
        return FakeHttpResponse(self._packages[celex], {"Content-Type": "application/zip"})

    @property
    def requested(self) -> list[str]:
        return [request.full_url.rsplit("/", 1)[-1] for request in self.requests]


@pytest.fixture
def cellar() -> FakeCellar:
    return FakeCellar()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Testy musí projít offline — jakýkoli pokus o spojení je chyba."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Test se pokusil o síťové spojení.")

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> FakeEndpoint:
    """Falešný HTTP endpoint místo `urllib.request.urlopen`; odpovědi si test připraví sám."""
    fake = FakeEndpoint()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


class FakeSparqlClient:
    """Náhrada SPARQL klienta: podle obsahu dotazu vrátí připravené řádky."""

    def __init__(self) -> None:
        self.queries: list[str] = []
        self._responses: list[tuple[str, list[Row]]] = []

    def respond_with_rows(self, marker: str, rows: list[Row]) -> None:
        """Na dotaz obsahující `marker` odpoví danými řádky."""
        self._responses.insert(0, (marker, rows))

    def respond_with_recording(self, marker: str, file_name: str) -> None:
        """Na dotaz obsahující `marker` odpoví nahranou odpovědí z `fixtures/sparql/`."""
        payload = json.loads((SPARQL_FIXTURES / file_name).read_text(encoding="utf-8"))
        self.respond_with_rows(marker, rows_from_results(payload))

    def select(self, query: str) -> list[Row]:
        self.queries.append(query)
        for marker, rows in self._responses:
            if marker in query:
                return list(rows)
        raise AssertionError(f"Nečekaný SPARQL dotaz: {query}")


def respond_with_cellar_acts(client: FakeSparqlClient) -> None:
    """Nahrané odpovědi Cellaru o aktech: popis, dny použitelnosti a české opravy."""
    client.respond_with_recording("cdm:expression_title", "cellar_acts.json")
    client.respond_with_recording("annotation:type_of_date", "cellar_application_days.json")
    client.respond_with_recording(
        "cdm:resource_legal_corrects_resource_legal", "cellar_corrections.json"
    )


@pytest.fixture
def sparql_client() -> FakeSparqlClient:
    """Prázdný falešný SPARQL klient; odpovědi si test připraví sám."""
    return FakeSparqlClient()


@pytest.fixture
def oz_client(sparql_client: FakeSparqlClient) -> FakeSparqlClient:
    """SPARQL klient s nahranými odpověďmi pro občanský zákoník (sb/2012/89)."""
    sparql_client.respond_with_recording(CITATION_QUERY, "oz_citation.json")
    sparql_client.respond_with_recording(VERSIONS_QUERY, "oz_versions.json")
    sparql_client.respond_with_recording(FRAGMENTS_QUERY, "oz_2026_fragments_excerpt.json")
    return sparql_client


@pytest.fixture
def oz_catalog(oz_client: FakeSparqlClient) -> EsbirkaCatalog:
    """Katalog e-Sbírky nad nahranými odpověďmi pro občanský zákoník."""
    return EsbirkaCatalog(oz_client)


def chunk_row(
    chunk_id: str, version_id: str = OZ_ACT_VERSION.version_id, text: str = "text", **fields: Any
) -> dict[str, Any]:
    """Řádek tabulky chunků se všemi sloupci.

    Vektor je z otisku textu jako u `FakeEncoder` a termy fulltextu z textu jako u indexeru.
    """
    base = {
        "vector": fake_vector(text),
        "embed_text": text,
        "id": chunk_id,
        "act_id": "cz/sb/2012/89",
        "version_id": version_id,
        "act_citation": "89/2012 Sb.",
        "unit": "paragraf",
        "number": "1",
        "label": "§ 1",
        "part": 1,
        "part_count": 1,
        "ordinal": 1,
        "heading": "",
        "group_heading": "",
        "breadcrumb": "",
        "text": text,
        "footnotes": [],
        "eli": "",
        "valid_from": "2026-01-01",
        "valid_to": None,
        "content_hash": f"otisk {text}",
        "source": "test",
        "char_count": len(text),
        "search_text": " ".join(search_terms(text)),
    }
    return base | fields


def fake_vector(text: str) -> list[float]:
    """Deterministický vektor z otisku textu: stejný text dá vždy stejný vektor."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [byte / 255 - 0.5 for byte in digest[:FAKE_DIMENSIONS]]


class FakeTimer:
    """Naplánovaná akce, kterou spustí až test."""

    def __init__(self, delay: timedelta, action: Callable[[], None]) -> None:
        self.delay = delay
        self.action = action
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class FakeScheduler:
    """Plánovač bez času: test spustí naplánovanou akci sám."""

    def __init__(self) -> None:
        self.timers: list[FakeTimer] = []

    def schedule(self, delay: timedelta, action: Callable[[], None]) -> FakeTimer:
        timer = FakeTimer(delay, action)
        self.timers.append(timer)
        return timer

    def fire_last(self) -> None:
        self.timers[-1].action()


class FakeEncoder:
    """Encoder bez modelu: vektor z otisku textu. Zaznamená každou dávku, kterou dostal.

    Text delší než `context_chars` ohlásí jako zkrácený na kontext modelu.
    """

    def __init__(self, context_chars: int | None = None) -> None:
        self.batches: list[list[str]] = []
        self._context_chars = context_chars

    def encode(self, texts: Sequence[str]) -> Encoding:
        self.batches.append(list(texts))
        return Encoding(
            vectors=[fake_vector(text) for text in texts],
            truncated=frozenset(
                index for index, text in enumerate(texts) if self._exceeds_context(text)
            ),
        )

    def _exceeds_context(self, text: str) -> bool:
        return self._context_chars is not None and len(text) > self._context_chars


OLLAMA_CONTEXT_ERROR = "the input length exceeds the context length"
# Kontext, se kterým Ollama spustí model, když požadavek `num_ctx` neuvede.
OLLAMA_DEFAULT_NUM_CTX = 4096


@dataclass(frozen=True)
class FakeOllamaModel:
    digest: str
    context_tokens: int
    architecture: str = "bert"


class FakeOllamaServer:
    """Náhrada Ollamy: vektor z otisku textu, jeden znak textu je jeden token.

    Zaznamená adresy, na které se klienti připojili, a každou vyřízenou dávku textů.
    Jako skutečná Ollama spouští model s kontextem z volby `num_ctx` požadavku, bez ní
    s výchozím `default_num_ctx`, a nikdy s větším, než kolik model umí.
    """

    def __init__(self) -> None:
        self.models = {
            "nomic-embed-text:latest": FakeOllamaModel("sha256:nomic", 2048, "nomic-bert"),
            "bge-m3:latest": FakeOllamaModel("sha256:bge", 8192),
        }
        self.hosts: list[str | None] = []
        self.embedded: list[tuple[str, list[str]]] = []
        self.connection_error: Exception | None = None
        self.version = "0.0.0"
        self.version_requests: list[str] = []
        self.default_num_ctx = OLLAMA_DEFAULT_NUM_CTX

    def running_context(self, name: str, options: Mapping[str, Any] | None) -> int:
        """Kontext, se kterým Ollama model spustí pro požadavek s danými volbami."""
        requested = int((options or {}).get("num_ctx", self.default_num_ctx))
        return min(self.models[name].context_tokens, requested)

    def urlopen(self, url: str, timeout: float | None = None) -> io.BytesIO:
        """Odpověď na `GET /api/version`, jediné, na co se Ollamy neptá její klient."""
        self._require_connection()
        self.version_requests.append(url)
        return io.BytesIO(json.dumps({"version": self.version}).encode())

    def client(self, host: str | None = None, **options: Any) -> FakeOllamaClient:
        self.hosts.append(host)
        return FakeOllamaClient(self)

    @property
    def embedded_batches(self) -> list[list[str]]:
        return [texts for _, texts in self.embedded]

    def model_name(self, requested: str) -> str:
        """Jméno, pod kterým model vede Ollama: bez značky se myslí `latest`."""
        self._require_connection()
        name = requested if ":" in requested else f"{requested}:latest"
        if name not in self.models:
            raise ollama.ResponseError(f'model "{requested}" not found, try pulling it first', 404)
        return name

    def _require_connection(self) -> None:
        if self.connection_error is not None:
            raise self.connection_error


class FakeOllamaClient:
    """Klient falešné Ollamy se stejnými metodami, jaké z `ollama.Client` používá encoder."""

    def __init__(self, server: FakeOllamaServer) -> None:
        self._server = server

    def embed(
        self,
        model: str,
        input: Sequence[str],
        truncate: bool,
        options: Mapping[str, Any] | None = None,
    ) -> ollama.EmbedResponse:
        name = self._server.model_name(model)
        context = self._server.running_context(name, options)
        if not truncate and any(len(text) > context for text in input):
            raise ollama.ResponseError(OLLAMA_CONTEXT_ERROR, 400)
        self._server.embedded.append((name, list(input)))
        return ollama.EmbedResponse(embeddings=[fake_vector(text[:context]) for text in input])

    def list(self) -> ollama.ListResponse:
        self._server._require_connection()
        return ollama.ListResponse(
            models=[
                ollama.ListResponse.Model(model=name, digest=model.digest)
                for name, model in self._server.models.items()
            ]
        )

    def show(self, model: str) -> ollama.ShowResponse:
        described = self._server.models[self._server.model_name(model)]
        return ollama.ShowResponse(
            model_info={
                "general.architecture": described.architecture,
                f"{described.architecture}.context_length": described.context_tokens,
            }
        )


@pytest.fixture
def ollama_server(monkeypatch: pytest.MonkeyPatch) -> FakeOllamaServer:
    """Falešná Ollama místo `ollama.Client` a `urlopen`: kdo se na Ollamu obrátí, mluví s ní."""
    server = FakeOllamaServer()
    monkeypatch.setattr(ollama, "Client", server.client)
    monkeypatch.setattr(urllib.request, "urlopen", server.urlopen)
    return server


class FakeSentenceModel:
    """Model sentence-transformers v paměti: vektor z otisku textu, jeden znak je jeden token.

    Zaznamená každou dávku a prompt, se kterým ji dostal. Text nad `max_seq_length`
    zkrátí stejně mlčky jako skutečný model.
    """

    def __init__(self, max_seq_length: int | None = 512) -> None:
        self.max_seq_length = max_seq_length
        self.encoded: list[list[str]] = []
        self.prompts: list[str] = []
        self.failure: Exception | None = None

    def tokenizer(self, text: Sequence[str], *, truncation: bool) -> dict[str, list[list[int]]]:
        return {"input_ids": [[0] * len(one) for one in text]}

    def encode(
        self, inputs: Sequence[str], *, prompt: str, batch_size: int, show_progress_bar: bool
    ) -> npt.NDArray[np.float64]:
        if self.failure is not None:
            raise self.failure
        self.encoded.append(list(inputs))
        self.prompts.append(prompt)
        return np.asarray([fake_vector(text[: self.max_seq_length]) for text in inputs])


@dataclass(frozen=True)
class FakeHubModel:
    revision: str
    max_seq_length: int | None


TORCH_DEVICE_TYPES = ("cpu", "cuda")
COMMIT_HASH = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class FakeResolvedRevision:
    resolved: str


class FakeRevisionResolutionError(Exception):
    """Jako `huggingface_hub.errors.RevisionResolutionError`: hub nedostupný a v cache nic."""


SENTENCE_TRANSFORMERS_LIBRARIES = ("sentence_transformers", "huggingface_hub", "torch")


class FakeSentenceTransformers:
    """Náhrada knihoven sentence-transformers, huggingface_hub a torch.

    Zná modely z hubu a ví, které z nich jsou v které místní cache (`None` je výchozí
    cache hubu). Bez sítě (`online = False`) zná hub jen revize z cache. Zaznamená, co se
    načetlo, v jaké revizi a kam.
    """

    def __init__(self) -> None:
        self.hub = {
            "BAAI/bge-m3": FakeHubModel("5617a9f61b028005a4858fdac845db406aefb181", 8192),
            "intfloat/multilingual-e5-small": FakeHubModel(
                "c007d7ef6fd86656326059b28395a7a03a7c5846", 512
            ),
        }
        self.online = True
        self.cached: set[tuple[str | None, str]] = {(None, repo_id) for repo_id in self.hub}
        self.loaded: list[tuple[str, str | None]] = []
        self.loaded_revisions: list[str | None] = []
        self.models: list[FakeSentenceModel] = []
        self.version = "0.0.0"
        self.torch_version = "0.0.0"
        self.cuda_available = True

    def load(
        self,
        name: str,
        device: str | None = None,
        revision: str | None = None,
        cache_folder: str | None = None,
    ) -> FakeSentenceModel:
        self._require_repository(name)
        self._require_device(device)
        self.loaded.append((name, device))
        self.loaded_revisions.append(revision)
        self.models.append(FakeSentenceModel(self.hub[name].max_seq_length))
        return self.models[-1]

    def _require_device(self, device: str | None) -> None:
        """Torch odmítne neznámé zařízení jinou chybou než CUDA, se kterou nebyl sestaven."""
        if device is not None and device.split(":")[0] not in TORCH_DEVICE_TYPES:
            raise RuntimeError(f"Expected one of cpu, cuda device type at start of: {device}")
        if device == "cuda" and not self.cuda_available:
            raise AssertionError("Torch not compiled with CUDA enabled")

    def resolve_revision(
        self, repo_id: str, *, revision: str | None = None, cache_dir: str | None = None
    ) -> FakeResolvedRevision:
        """Commit, na který ukazuje revize; bez revize poslední commit v hubu."""
        if revision is not None and COMMIT_HASH.fullmatch(revision):
            return FakeResolvedRevision(resolved=revision)
        if not self.online and (cache_dir, repo_id) not in self.cached:
            raise FakeRevisionResolutionError(f"Cannot resolve {repo_id}: offline, not cached.")
        self._require_repository(repo_id)
        return FakeResolvedRevision(resolved=self.hub[repo_id].revision)

    def _require_repository(self, repo_id: str) -> None:
        if self.online and repo_id not in self.hub:
            raise OSError(
                f"Repository Not Found for url: https://huggingface.co/api/models/{repo_id}."
            )

    def modules(self) -> dict[str, SimpleNamespace]:
        return {
            "sentence_transformers": SimpleNamespace(
                SentenceTransformer=self.load, __version__=self.version
            ),
            "huggingface_hub": SimpleNamespace(
                resolve_revision=self.resolve_revision,
                errors=SimpleNamespace(RevisionResolutionError=FakeRevisionResolutionError),
            ),
            "torch": SimpleNamespace(__version__=self.torch_version),
        }


@pytest.fixture
def sentence_transformers(monkeypatch: pytest.MonkeyPatch) -> FakeSentenceTransformers:
    """Falešné knihovny místo sentence-transformers, huggingface_hub a torch.

    Verze knihoven se čtou až při dotazu, proto se moduly staví z atributů náhrady líně.
    """
    library = FakeSentenceTransformers()
    for name in SENTENCE_TRANSFORMERS_LIBRARIES:
        monkeypatch.setitem(sys.modules, name, cast(ModuleType, _LazyModule(library, name)))
    return library


class _FakeLibraries(Protocol):
    def modules(self) -> dict[str, SimpleNamespace]: ...


class _LazyModule:
    """Modul, jehož atributy se berou z náhrady až ve chvíli, kdy se na ně někdo zeptá."""

    def __init__(self, library: _FakeLibraries, name: str) -> None:
        self._library = library
        self._name = name

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._library.modules()[self._name], attribute)


FAKE_BOS_ID, FAKE_PAD_ID, FAKE_EOS_ID = 0, 1, 2
FAKE_PAD_TOKEN = "<pad>"
_FIRST_CHARACTER_ID = 3


@dataclass(frozen=True)
class FakeTokenEncoding:
    ids: list[int]
    overflowing: list[object]


class FakeTokenizer:
    """Tokenizér v paměti: začátek, jeden token za každý znak, konec.

    Zkracuje jako knihovna tokenizers: obsah ořízne tak, aby se s oběma speciálními
    tokeny vešel do limitu, a zbytek ohlásí v `overflowing`.
    """

    def __init__(self) -> None:
        self.max_length: int | None = None
        # Soubor tokenizéru může výplň zapínat; encoder si ji dělá sám.
        self.pads = True

    def enable_truncation(self, max_length: int) -> None:
        self.max_length = max_length

    def no_padding(self) -> None:
        self.pads = False

    def token_to_id(self, token: str) -> int | None:
        return FAKE_PAD_ID if token == FAKE_PAD_TOKEN else None

    def encode_batch(self, input: Sequence[str]) -> list[FakeTokenEncoding]:
        return [self._encode(text) for text in input]

    def _encode(self, text: str) -> FakeTokenEncoding:
        kept = text if self.max_length is None else text[: self.max_length - 2]
        ids = [
            FAKE_BOS_ID,
            *(ord(character) + _FIRST_CHARACTER_ID for character in kept),
            FAKE_EOS_ID,
        ]
        return FakeTokenEncoding(ids=ids, overflowing=[object()] if kept != text else [])


class FakeOnnxSession:
    """Model ONNX v paměti: z tokenů a masky přečte text zpět a vrátí vektor z jeho otisku.

    Zaznamená každou dávku vstupů a jména výstupů, o které byl požádán. Výpočet selže
    chybou `failure`, když je nastavená.
    """

    def __init__(self, outputs: Sequence[str] = ("token_embeddings", "sentence_embedding")) -> None:
        self.inputs = ["input_ids", "attention_mask"]
        self.outputs = list(outputs)
        self.failure: Exception | None = None
        self.feeds: list[Mapping[str, npt.NDArray[np.int64]]] = []
        self.requested: list[list[str]] = []

    def get_inputs(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=name) for name in self.inputs]

    def get_outputs(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=name) for name in self.outputs]

    def run(
        self, output_names: Sequence[str], input_feed: Mapping[str, npt.NDArray[np.int64]]
    ) -> list[npt.NDArray[np.float64]]:
        if self.failure is not None:
            raise self.failure
        self.requested.append(list(output_names))
        self.feeds.append(input_feed)
        return [np.asarray([fake_vector(text) for text in self.texts(input_feed)])]

    @staticmethod
    def texts(input_feed: Mapping[str, npt.NDArray[np.int64]]) -> list[str]:
        """Texty dávky, jak je model vidí: bez speciálních tokenů a bez výplně."""
        return [
            "".join(
                chr(int(token) - _FIRST_CHARACTER_ID)
                for token, attended in zip(ids, mask, strict=True)
                if attended and token >= _FIRST_CHARACTER_ID
            )
            for ids, mask in zip(input_feed["input_ids"], input_feed["attention_mask"], strict=True)
        ]


ONNX_LIBRARIES = ("onnxruntime", "tokenizers", "huggingface_hub")


class FakeOnnxRuntimeError(Exception):
    """Jako výjimky ONNX Runtime: jejich jediným společným předkem je `Exception`."""


class FakeOnnxLibraries:
    """Náhrada knihoven onnxruntime, tokenizers a huggingface_hub.

    Hub zná jeden repozitář a snímek jeho nejnovější revize v `cache`; soubory snímku jdou
    před načtením upravit nebo smazat. Snímek jiné revize vznikne, až když se o ni žádá.
    Zaznamená, co se z hubu žádalo a s čím vznikla session. Vznik session selže chybou
    `session_failure` a načtení tokenizéru chybou `tokenizer_failure`, když jsou nastavené.
    """

    def __init__(self, cache: Path) -> None:
        self.revision = "5617a9f61b028005a4858fdac845db406aefb181"
        self._snapshots = cache / "models--BAAI--bge-m3" / "snapshots"
        self.snapshot = self._snapshots / self.revision
        self.repositories = {"BAAI/bge-m3"}
        self.downloads: list[tuple[str, list[str]]] = []
        self.sessions: list[tuple[str, list[str]]] = []
        self.session = FakeOnnxSession()
        self.tokenizer = FakeTokenizer()
        self.session_failure: Exception | None = None
        self.tokenizer_failure: Exception | None = None
        self.version = "0.0.0"
        self._write_snapshot(self.snapshot)

    def _write_snapshot(self, snapshot: Path) -> None:
        (snapshot / "onnx").mkdir(parents=True)
        (snapshot / "onnx" / "model.onnx").write_bytes(b"")
        (snapshot / "onnx" / "tokenizer.json").write_text("{}", encoding="utf-8")
        (snapshot / "onnx" / "special_tokens_map.json").write_text(
            json.dumps({"pad_token": FAKE_PAD_TOKEN}), encoding="utf-8"
        )
        (snapshot / "sentence_bert_config.json").write_text(
            json.dumps({"max_seq_length": 8192}), encoding="utf-8"
        )

    def snapshot_download(
        self, repo_id: str, *, allow_patterns: Sequence[str], revision: str | None = None
    ) -> str:
        # Jméno, které není `jméno` ani `prostor/jméno`, hub odmítne dřív, než se zeptá serveru.
        if repo_id.count("/") > 1 or " " in repo_id:
            raise ValueError(
                f"Repo id must be in the form 'repo_name' or 'namespace/repo_name': '{repo_id}'."
            )
        if repo_id not in self.repositories:
            raise OSError(
                f"Repository Not Found for url: https://huggingface.co/api/models/{repo_id}."
            )
        self.downloads.append((repo_id, list(allow_patterns)))
        snapshot = self._snapshots / (revision or self.revision)
        if not snapshot.exists():
            self._write_snapshot(snapshot)
        return str(snapshot)

    def inference_session(self, path: str, providers: Sequence[str]) -> FakeOnnxSession:
        if self.session_failure is not None:
            raise self.session_failure
        self.sessions.append((path, list(providers)))
        return self.session

    def tokenizer_from_file(self, path: str) -> FakeTokenizer:
        if self.tokenizer_failure is not None:
            raise self.tokenizer_failure
        return self.tokenizer

    def modules(self) -> dict[str, SimpleNamespace]:
        return {
            "onnxruntime": SimpleNamespace(
                InferenceSession=self.inference_session, __version__=self.version
            ),
            "tokenizers": SimpleNamespace(
                Tokenizer=SimpleNamespace(from_file=self.tokenizer_from_file)
            ),
            "huggingface_hub": SimpleNamespace(snapshot_download=self.snapshot_download),
        }


@pytest.fixture
def onnx_libraries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOnnxLibraries:
    """Falešné knihovny místo onnxruntime, tokenizers a huggingface_hub."""
    libraries = FakeOnnxLibraries(tmp_path / "hub")
    for name in ONNX_LIBRARIES:
        monkeypatch.setitem(sys.modules, name, cast(ModuleType, _LazyModule(libraries, name)))
    return libraries


FAKE_PROFILE = EmbeddingProfile(
    backend="fake",
    model="fake-hash",
    revision="1",
    dimensions=FAKE_DIMENSIONS,
    context_tokens=512,
)


class FailingEncoder:
    """Encoder, jehož model spadne při prvním embeddingu."""

    def encode(self, texts: Sequence[str]) -> Encoding:
        raise RuntimeError("model spadl")


@pytest.fixture
def encoder() -> FakeEncoder:
    return FakeEncoder()


@pytest.fixture
def model(encoder: FakeEncoder) -> EmbeddingModel:
    """Připojený falešný model; co embedoval, je vidět na fixture `encoder`."""
    return EmbeddingModel(profile=FAKE_PROFILE, embedder=PrefixingEmbedder(encoder))


# ---------------------------------------------------------------------------
# Korpus pro vyhodnocení modelů
# ---------------------------------------------------------------------------

CORPUS_OZ_FILE = "sb_2012_89.json"


def corpus_chunk(number: str, text: str, **fields: Any) -> ChunkRecord:
    """Chunk paragrafu občanského zákoníku, jak ho zapisuje chunker e-Sbírky."""
    base = {
        "id": f"{OZ_ACT_VERSION.version_id}/par_{number}",
        "number": number,
        "unit": "paragraf",
        "label": f"§ {number}",
        "text": text,
        "embed_text": f"§ {number}\n{text}",
        "part": 1,
        "part_count": 1,
        "eli": f"/eli/cz/sb/2012/89/2026-01-01/par_{number}",
        "content_hash": hashlib.sha256(f"§ {number}\n{text}".encode()).hexdigest(),
        "source": "e-Sbírka sb/2012/89/2026-01-01",
        "char_count": len(text),
    }
    return base | fields


def write_corpus(
    directory: Path, chunks: list[ChunkRecord], description: str = "max_chars = 8000\n"
) -> Path:
    """Korpus verze v1 s jedním souborem chunků občanského zákoníku."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "corpus.toml").write_text(f'version = "v1"\n{description}', encoding="utf-8")
    write_chunk_file(
        directory / CORPUS_OZ_FILE,
        ChunkFile(act=OZ_ACT, version=OZ_ACT_VERSION, chunks=chunks),
    )
    return directory


TOPICS = ("nájem", "kup", "děd")
# Bez stálé složky by text bez tématu dal nulový vektor, který nemá směr.
TOPIC_BIAS = 0.01
TOPIC_PROFILE = EmbeddingProfile(
    backend="fake",
    model="topics",
    revision="1",
    dimensions=len(TOPICS) + 1,
    context_tokens=512,
)


class TopicEncoder:
    """Encoder bez modelu, u kterého jde pořadí předvídat: složky vektoru počítají témata.

    Text delší než `context_chars` ohlásí jako zkrácený na kontext modelu.
    """

    def __init__(self, context_chars: int | None = None) -> None:
        self.batches: list[list[str]] = []
        self._context_chars = context_chars

    def encode(self, texts: Sequence[str]) -> Encoding:
        self.batches.append(list(texts))
        return Encoding(
            vectors=[self._vector(text) for text in texts],
            truncated=frozenset(
                index for index, text in enumerate(texts) if self._exceeds_context(text)
            ),
        )

    def _vector(self, text: str) -> list[float]:
        return [float(text.lower().count(topic)) for topic in TOPICS] + [TOPIC_BIAS]

    def _exceeds_context(self, text: str) -> bool:
        return self._context_chars is not None and len(text) > self._context_chars
