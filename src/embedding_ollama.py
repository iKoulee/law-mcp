"""Embedding přes Ollamu: `OllamaEncoder` nad klientem z balíčku `ollama`."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Protocol

from ollama import EmbedResponse, ListResponse, ProcessResponse, ResponseError, ShowResponse

from embedding import EmbeddingBackendError, Encoding, ModelFacts, Vector

BACKEND = "ollama"
DEFAULT_TAG = "latest"
CONTEXT_LENGTH_KEY = ".context_length"

# Ollama model spustí až s prvním požadavkem; teprve potom o něm ví, s jakým kontextem běží.
LOAD_PROBE = "test"

VERSION_PATH = "/api/version"
VERSION_TIMEOUT_SECONDS = 10

# Ollama nemá pro text nad kontext modelu vlastní kód chyby, pozná se jen podle zprávy.
CONTEXT_EXCEEDED = "exceeds the context length"


class OllamaClient(Protocol):
    """Co encoder potřebuje z `ollama.Client`."""

    def embed(self, model: str, input: Sequence[str], truncate: bool) -> EmbedResponse: ...

    def list(self) -> ListResponse: ...

    def ps(self) -> ProcessResponse: ...

    def show(self, model: str) -> ShowResponse: ...


def server_version(host: str) -> str:
    """Verze Ollamy na dané adrese. Klient z balíčku `ollama` se na ni zeptat neumí."""
    try:
        with urllib.request.urlopen(
            f"{host}{VERSION_PATH}", timeout=VERSION_TIMEOUT_SECONDS
        ) as response:
            return str(json.load(response)["version"])
    except OSError as error:
        raise _unreachable(error) from error


def _unreachable(error: OSError) -> EmbeddingBackendError:
    return EmbeddingBackendError(
        f"Ollama neodpovídá: {error}. Zkontroluj, že běží (ollama serve) a že sedí adresa."
    )


class OllamaEncoder:
    """Embeduje texty jedním modelem Ollamy."""

    def __init__(self, client: OllamaClient, model: str) -> None:
        self._client = client
        self._model = model

    def encode(self, texts: Sequence[str]) -> Encoding:
        """Embeduje celou dávku naráz; když se do kontextu nevejde, zjistí po textech, co zkrátit.

        Ollama neumí text tokenizovat předem. Na text nad kontext ale odpoví chybou,
        když jí zkracování zakážeme, a podle toho se zkrácené texty poznají přesně.
        """
        try:
            return Encoding(vectors=self._embed(texts, truncate=False))
        except _ContextExceededError:
            return self._encode_one_by_one(texts)

    def _encode_one_by_one(self, texts: Sequence[str]) -> Encoding:
        vectors: list[Vector] = []
        truncated: set[int] = set()
        for position, text in enumerate(texts):
            try:
                vectors.extend(self._embed([text], truncate=False))
            except _ContextExceededError:
                vectors.extend(self._embed([text], truncate=True))
                truncated.add(position)
        return Encoding(vectors=vectors, truncated=frozenset(truncated))

    def describe(self) -> ModelFacts:
        """Jméno se značkou a digest z výpisu modelů, kontext, se kterým model běží."""
        listed = self._listed_model()
        return ModelFacts(
            model=listed.name,
            revision=listed.digest,
            context_tokens=self._running_context(listed.name),
        )

    def _running_context(self, name: str) -> int:
        """Kontext, na který Ollama texty zkracuje.

        Bývá menší, než kolik model umí: Ollama ho omezuje svým výchozím `num_ctx`.
        Starší Ollama kontext běžícího modelu neuvádí, pak zbývá jen údaj z popisu modelu.
        """
        self._embed([LOAD_PROBE], truncate=True)
        for running in self._ask(self._client.ps).models:
            if running.name == name and running.context_length is not None:
                return running.context_length
        details = self._ask(lambda: self._client.show(name))
        return _context_length(details.modelinfo or {})

    def _listed_model(self) -> _ListedModel:
        accepted_names = {self._model, f"{self._model}:{DEFAULT_TAG}"}
        for model in self._ask(self._client.list).models:
            if model.model in accepted_names:
                return _ListedModel(name=model.model, digest=model.digest or "")
        raise self._unknown_model()

    def _embed(self, texts: Sequence[str], *, truncate: bool) -> list[Vector]:
        response = self._ask(lambda: self._client.embed(self._model, texts, truncate=truncate))
        return [list(vector) for vector in response.embeddings]

    def _ask[Response](self, request: Callable[[], Response]) -> Response:
        """Pošle požadavek a chyby klienta přeloží na chyby, kterým rozumí zbytek programu."""
        try:
            return request()
        except ResponseError as error:
            raise self._translated(error) from error
        except ConnectionError as error:
            raise _unreachable(error) from error

    def _translated(self, error: ResponseError) -> Exception:
        if error.status_code == HTTPStatus.BAD_REQUEST and CONTEXT_EXCEEDED in error.error:
            return _ContextExceededError()
        if error.status_code == HTTPStatus.NOT_FOUND:
            return self._unknown_model()
        return EmbeddingBackendError(f"Ollama odmítla požadavek na model {self._model}: {error}")

    def _unknown_model(self) -> EmbeddingBackendError:
        return EmbeddingBackendError(
            f"Ollama nezná model {self._model}. Stáhni ho: ollama pull {self._model}"
        )


@dataclass(frozen=True)
class _ListedModel:
    name: str
    digest: str


def _context_length(model_info: Mapping[str, Any]) -> int:
    """Klíč nese jméno architektury modelu, např. `bert.context_length`."""
    for key, value in model_info.items():
        if key.endswith(CONTEXT_LENGTH_KEY):
            return int(value)
    raise EmbeddingBackendError("Ollama u modelu neuvádí délku kontextu.")


class _ContextExceededError(Exception):
    """Některý text dávky se nevešel do kontextu modelu a zkracování bylo zakázané."""
