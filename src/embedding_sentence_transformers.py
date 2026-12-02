"""Embedding v procesu: `SentenceTransformersEncoder` nad modelem z knihovny sentence-transformers."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

from embedding import EmbeddingBackendError, Encoding, ModelFacts, Vector
from embedding_batching import DEFAULT_LIMITS, plan_batches
from embedding_libraries import OptionalLibraries

BACKEND = "sentence-transformers"

# Prázdný prompt vypne výchozí prompt modelu. Prefixy přidává `PrefixingEmbedder`,
# aby o tom, co model dostal, rozhodoval jen profil.
NO_PROMPT = ""
TOKEN_IDS_KEY = "input_ids"

_LIBRARIES = OptionalLibraries(
    backend=BACKEND, install_command="uv sync --extra sentence-transformers"
)

# Kam sentence-transformers ukládá modely; bez proměnné do výchozí cache hubu.
CACHE_FOLDER_VARIABLE = "SENTENCE_TRANSFORMERS_HOME"

# Chyby, kterými knihovny selžou při načítání: hub hlásí OSError, torch neznámé zařízení
# RuntimeError a CUDA, se kterou nebyl sestaven, AssertionError.
LOAD_ERRORS: tuple[type[Exception], ...] = (OSError, RuntimeError, AssertionError)


class Tokenizer(Protocol):
    def __call__(
        self, text: Sequence[str], *, truncation: bool
    ) -> Mapping[str, Sequence[Sequence[int]]]: ...


class SentenceModel(Protocol):
    """Co encoder potřebuje ze `sentence_transformers.SentenceTransformer`."""

    @property
    def max_seq_length(self) -> int | None: ...

    @property
    def tokenizer(self) -> Tokenizer: ...

    def encode(
        self, inputs: Sequence[str], *, prompt: str, batch_size: int, show_progress_bar: bool
    ) -> npt.NDArray[np.floating]: ...


class SentenceTransformersEncoder:
    """Embeduje texty jedním modelem načteným do procesu."""

    def __init__(self, model: SentenceModel, *, name: str, revision: str) -> None:
        self._model = model
        self._name = name
        self._revision = revision

    def encode(self, texts: Sequence[str]) -> Encoding:
        """Embeduje texty po dávkách podle délky a vrátí vektory v pořadí vstupu.

        Model text nad svůj kontext zkracuje mlčky; které to byly, se pozná podle počtu tokenů.
        """
        token_counts = self._token_counts(texts)
        limit = self._context_tokens()
        kept_counts = [min(count, limit) for count in token_counts]
        vectors: dict[int, Vector] = {}
        for batch in plan_batches(kept_counts, DEFAULT_LIMITS):
            encoded = self._encode_batch([texts[position] for position in batch])
            vectors.update(zip(batch, encoded, strict=True))
        return Encoding(
            vectors=[vectors[position] for position in range(len(texts))],
            truncated=frozenset(
                position for position, count in enumerate(token_counts) if count > limit
            ),
        )

    def _encode_batch(self, texts: Sequence[str]) -> list[Vector]:
        try:
            encoded = self._model.encode(
                texts, prompt=NO_PROMPT, batch_size=len(texts), show_progress_bar=False
            )
        except RuntimeError as error:
            # Torch hlásí jako RuntimeError i nedostatek paměti a chyby zařízení.
            raise EmbeddingBackendError(
                f"Model {self._name} embedding nedokončil: {error}"
            ) from error
        vectors: list[Vector] = encoded.tolist()
        return vectors

    def describe(self) -> ModelFacts:
        return ModelFacts(
            model=self._name, revision=self._revision, context_tokens=self._context_tokens()
        )

    def _token_counts(self, texts: Sequence[str]) -> list[int]:
        token_ids = self._model.tokenizer(list(texts), truncation=False)[TOKEN_IDS_KEY]
        return [len(tokens) for tokens in token_ids]

    def _context_tokens(self) -> int:
        limit = self._model.max_seq_length
        if limit is None:
            raise EmbeddingBackendError(f"Model {self._name} neuvádí délku kontextu.")
        return limit


def load(
    name: str, *, device: str | None, revision: str | None = None
) -> SentenceTransformersEncoder:
    """Načte model do procesu. Co v místní cache chybí, stáhne knihovna z Hugging Face.

    `revision` je commit, větev nebo značka; bez ní se načte nejnovější commit.
    `device` je zařízení podle torch (`cpu`, `cuda`); bez něj si ho knihovna zvolí sama.
    """
    library = _LIBRARIES.load("sentence_transformers")
    _refuse_directory(name)
    cache_folder = os.environ.get(CACHE_FOLDER_VARIABLE)
    commit = _resolved_commit(name, revision, cache_folder)
    try:
        model = library.SentenceTransformer(
            name, device=device, revision=commit, cache_folder=cache_folder
        )
    except LOAD_ERRORS as error:
        raise EmbeddingBackendError(f"Model {name} se nepodařilo načíst: {error}") from error
    return SentenceTransformersEncoder(model, name=name, revision=commit)


def library_version() -> str:
    """Verze knihovny a torch pod ní; rychlost i výsledky závisejí na obou."""
    library, torch = _LIBRARIES.load("sentence_transformers"), _LIBRARIES.load("torch")
    return f"{library.__version__} (torch {torch.__version__})"


def _refuse_directory(name: str) -> None:
    """Model z adresáře nemá revizi, takže by nešlo ověřit, že databázi čte týž model."""
    if Path(name).is_dir():
        raise EmbeddingBackendError(
            f"Model {name} je adresář a jeho revize nejde zjistit. "
            "Model musí být zadaný jménem repozitáře, ne cestou k adresáři."
        )


def _resolved_commit(name: str, revision: str | None, cache_folder: str | None) -> str:
    """Commit, který se načte. Bez sítě ho hub najde v cache, kam model uložila knihovna."""
    hub = _LIBRARIES.load("huggingface_hub")
    try:
        return str(hub.resolve_revision(name, revision=revision, cache_dir=cache_folder).resolved)
    except (*LOAD_ERRORS, ValueError, hub.errors.RevisionResolutionError) as error:
        raise EmbeddingBackendError(f"Revizi modelu {name} nejde zjistit: {error}") from error
