"""Embedding nezávislý na běhovém prostředí: popis modelu, protokoly a společná obálka.

Backend (Ollama, později model v procesu) je `TextEncoder`: z textů udělá vektory
a řekne, které texty musel zkrátit na kontext modelu. Co je na všech backendech
stejné, tedy prefixy dotazu a dokumentu, dělá `PrefixingEmbedder`. Indexer závisí
na `DocumentEmbedder`, server na `QueryEmbedder`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

type Vector = list[float]


class EmbeddingBackendError(RuntimeError):
    """Běhové prostředí modelu neodpovídá, model nezná nebo embedding odmítlo."""


@dataclass(frozen=True)
class EmbeddingProfile:
    """Čím a jak vznikají vektory. Dva vektory jdou porovnat, jen když mají stejný profil."""

    backend: str  # "ollama"
    model: str  # jméno, pod kterým model vede backend: "nomic-embed-text:latest"
    revision: str  # přesná verze modelu: digest v Ollamě, revize na Hugging Face
    dimensions: int
    context_tokens: int  # delší text model zkrátí
    query_prefix: str = ""
    document_prefix: str = ""


@dataclass(frozen=True)
class Prefixes:
    """Co se přidává před text podle jeho role; které prefixy model čeká, říká jeho dokumentace."""

    query: str = ""
    document: str = ""


@dataclass(frozen=True)
class ModelFacts:
    """Co o modelu ví jeho backend, aniž by cokoli embedoval."""

    model: str
    revision: str
    context_tokens: int


@dataclass(frozen=True)
class Encoding:
    """Vektory textů v pořadí vstupu a pozice textů, které model zkrátil na svůj kontext."""

    vectors: list[Vector]
    truncated: frozenset[int] = frozenset()


class TextEncoder(Protocol):
    """Běhové prostředí modelu: texty embeduje tak, jak je dostane."""

    def encode(self, texts: Sequence[str]) -> Encoding: ...


class ModelBackend(TextEncoder, Protocol):
    """Encoder, který umí svůj model i popsat. Potřebuje ho jen ten, kdo model připojuje."""

    def describe(self) -> ModelFacts: ...


class DocumentEmbedder(Protocol):
    """Co potřebuje ten, kdo ukládá chunky."""

    def embed_documents(self, texts: Sequence[str]) -> Encoding: ...


class QueryEmbedder(Protocol):
    """Co potřebuje ten, kdo hledá."""

    def embed_query(self, text: str) -> Vector: ...


class PrefixingEmbedder:
    """Embeduje dokumenty a dotazy s prefixy, které model pro každou z rolí předepisuje."""

    def __init__(
        self, encoder: TextEncoder, *, query_prefix: str = "", document_prefix: str = ""
    ) -> None:
        self._encoder = encoder
        self._query_prefix = query_prefix
        self._document_prefix = document_prefix

    def embed_documents(self, texts: Sequence[str]) -> Encoding:
        return self._encoder.encode([self._document_prefix + text for text in texts])

    def embed_query(self, text: str) -> Vector:
        return self._encoder.encode([self._query_prefix + text]).vectors[0]


@dataclass(frozen=True)
class EmbeddingModel:
    """Připojený model: jeho profil a embedder, který podle něj embeduje."""

    profile: EmbeddingProfile
    embedder: PrefixingEmbedder
