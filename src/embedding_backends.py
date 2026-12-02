"""Připojení embedding modelu podle jména backendu.

Jediné místo, které ví, jaké backendy existují. Nový backend je nová položka
v `BACKENDS`; indexer ani server se kvůli němu nemění.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import ollama

import embedding_ollama
import embedding_onnx
import embedding_sentence_transformers
from embedding import (
    EmbeddingBackendError,
    EmbeddingModel,
    EmbeddingProfile,
    ModelBackend,
    Prefixes,
    PrefixingEmbedder,
)
from embedding_ollama import OllamaEncoder

DEFAULT_OLLAMA_HOST = "http://localhost:11434"

# Dimenzi vektoru backendy neuvádějí jednotně, zjistí se embedováním zkušebního textu.
DIMENSION_PROBE = "test"


@dataclass(frozen=True)
class BackendSettings:
    """Kde backendy běží. Model samotný k nastavení nepatří, ten určuje profil."""

    ollama_host: str = DEFAULT_OLLAMA_HOST
    device: str | None = None  # zařízení modelu v procesu (`cpu`, `cuda`); bez něj volí knihovna


# Revize `None` je nejnovější, kterou backend má.
type BackendFactory = Callable[[str, str | None, BackendSettings], ModelBackend]
NEWEST = None


@dataclass(frozen=True)
class ModelChoice:
    """Který model se má připojit: běhové prostředí, jméno, pod kterým ho zná, a revize."""

    backend: str
    model: str
    revision: str | None = NEWEST


def _ollama_backend(model: str, revision: str | None, settings: BackendSettings) -> ModelBackend:
    # Ollama nabízí jen model, který má stažený; jestli je to ta revize, ověří `reopen`.
    return OllamaEncoder(ollama.Client(host=settings.ollama_host), model)


def _ollama_version(settings: BackendSettings) -> str:
    return embedding_ollama.server_version(settings.ollama_host)


def _sentence_transformers_backend(
    model: str, revision: str | None, settings: BackendSettings
) -> ModelBackend:
    return embedding_sentence_transformers.load(model, revision=revision, device=settings.device)


def _sentence_transformers_version(settings: BackendSettings) -> str:
    return embedding_sentence_transformers.library_version()


def _onnx_backend(model: str, revision: str | None, settings: BackendSettings) -> ModelBackend:
    return embedding_onnx.load(model, revision=revision, device=settings.device)


def _onnx_version(settings: BackendSettings) -> str:
    return embedding_onnx.library_version()


BACKENDS: Mapping[str, BackendFactory] = {
    embedding_ollama.BACKEND: _ollama_backend,
    embedding_onnx.BACKEND: _onnx_backend,
    embedding_sentence_transformers.BACKEND: _sentence_transformers_backend,
}
RUNTIME_VERSIONS: Mapping[str, Callable[[BackendSettings], str]] = {
    embedding_ollama.BACKEND: _ollama_version,
    embedding_onnx.BACKEND: _onnx_version,
    embedding_sentence_transformers.BACKEND: _sentence_transformers_version,
}
NO_PREFIXES = Prefixes()


def connect(
    choice: ModelChoice, settings: BackendSettings, prefixes: Prefixes = NO_PREFIXES
) -> EmbeddingModel:
    """Připojí model a zjistí jeho profil: přesnou verzi, kontext a dimenzi vektoru."""
    encoder = _backend(choice.backend, choice.model, choice.revision, settings)
    facts = encoder.describe()
    profile = EmbeddingProfile(
        backend=choice.backend,
        model=facts.model,
        revision=facts.revision,
        dimensions=len(encoder.encode([DIMENSION_PROBE]).vectors[0]),
        context_tokens=facts.context_tokens,
        query_prefix=prefixes.query,
        document_prefix=prefixes.document,
    )
    embedder = PrefixingEmbedder(
        encoder, query_prefix=prefixes.query, document_prefix=prefixes.document
    )
    return EmbeddingModel(profile=profile, embedder=embedder)


def runtime_version(backend: str, settings: BackendSettings) -> str:
    """Verze běhového prostředí, které za backendem stojí. Do profilu modelu nepatří."""
    _require_known(backend)
    return RUNTIME_VERSIONS[backend](settings)


def reopen(profile: EmbeddingProfile, settings: BackendSettings) -> PrefixingEmbedder:
    """Embedder modelu, kterým vznikly vektory s daným profilem.

    Vektory jiné verze modelu se s uloženými nedají porovnávat, proto se verze ověřuje.
    """
    encoder = _backend(profile.backend, profile.model, profile.revision, settings)
    current = encoder.describe().revision
    if current != profile.revision:
        raise EmbeddingBackendError(
            f"Model {profile.model} se od vzniku databáze změnil: databáze má verzi "
            f"{profile.revision}, backend {profile.backend} teď nabízí {current}. "
            "Vrať původní verzi modelu, nebo databázi přeindexuj."
        )
    return PrefixingEmbedder(
        encoder, query_prefix=profile.query_prefix, document_prefix=profile.document_prefix
    )


def open_unverified(backend: str, model: str, settings: BackendSettings) -> PrefixingEmbedder:
    """Embedder modelu, o kterém databáze nic neuložila (schéma 1, bez manifestu).

    Nejde ověřit, že jde o model, kterým databáze vznikla; je to odpovědnost toho, kdo ho volí.
    """
    return PrefixingEmbedder(_backend(backend, model, NEWEST, settings))


def _backend(
    backend: str, model: str, revision: str | None, settings: BackendSettings
) -> ModelBackend:
    _require_known(backend)
    return BACKENDS[backend](model, revision, settings)


def _require_known(backend: str) -> None:
    if backend not in BACKENDS:
        known = ", ".join(BACKENDS)
        raise EmbeddingBackendError(f"Neznámý backend {backend!r}, známé jsou: {known}.")
