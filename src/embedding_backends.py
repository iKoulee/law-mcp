"""Připojení embedding modelu podle jména backendu.

Jediné místo, které ví, jaké backendy existují. Nový backend je nová položka
v `BACKENDS`; indexer ani server se kvůli němu nemění.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import ollama

import embedding_ollama
from embedding import (
    EmbeddingBackendError,
    EmbeddingModel,
    EmbeddingProfile,
    ModelBackend,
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


type BackendFactory = Callable[[str, BackendSettings], ModelBackend]


def _ollama_backend(model: str, settings: BackendSettings) -> ModelBackend:
    return OllamaEncoder(ollama.Client(host=settings.ollama_host), model)


BACKENDS: Mapping[str, BackendFactory] = {embedding_ollama.BACKEND: _ollama_backend}


def connect(backend: str, model: str, settings: BackendSettings) -> EmbeddingModel:
    """Připojí model a zjistí jeho profil: přesnou verzi, kontext a dimenzi vektoru."""
    encoder = _backend(backend, model, settings)
    facts = encoder.describe()
    profile = EmbeddingProfile(
        backend=backend,
        model=facts.model,
        revision=facts.revision,
        dimensions=len(encoder.encode([DIMENSION_PROBE]).vectors[0]),
        context_tokens=facts.context_tokens,
    )
    return EmbeddingModel(profile=profile, embedder=PrefixingEmbedder(encoder))


def reopen(profile: EmbeddingProfile, settings: BackendSettings) -> PrefixingEmbedder:
    """Embedder modelu, kterým vznikly vektory s daným profilem.

    Vektory jiné verze modelu se s uloženými nedají porovnávat, proto se verze ověřuje.
    """
    encoder = _backend(profile.backend, profile.model, settings)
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
    return PrefixingEmbedder(_backend(backend, model, settings))


def _backend(backend: str, model: str, settings: BackendSettings) -> ModelBackend:
    if backend not in BACKENDS:
        known = ", ".join(BACKENDS)
        raise EmbeddingBackendError(f"Neznámý backend {backend!r}, známé jsou: {known}.")
    return BACKENDS[backend](model, settings)
