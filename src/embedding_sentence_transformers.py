"""Embedding v procesu: `SentenceTransformersEncoder` nad modelem z knihovny sentence-transformers."""

from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Protocol

import numpy as np
import numpy.typing as npt

from embedding import EmbeddingBackendError, Encoding, ModelFacts

BACKEND = "sentence-transformers"

# Prázdný prompt vypne výchozí prompt modelu. Prefixy přidává `PrefixingEmbedder`,
# aby o tom, co model dostal, rozhodoval jen profil.
NO_PROMPT = ""
ENCODE_BATCH_SIZE = 8
TOKEN_IDS_KEY = "input_ids"

# Soubor, který má v repozitáři každý model; podle jeho místa v cache se pozná revize.
REVISION_PROBE_FILE = "config.json"

INSTALL_COMMAND = "uv sync --extra sentence-transformers"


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
        vectors = self._model.encode(
            list(texts), prompt=NO_PROMPT, batch_size=ENCODE_BATCH_SIZE, show_progress_bar=False
        )
        return Encoding(vectors=vectors.tolist(), truncated=self._truncated(texts))

    def describe(self) -> ModelFacts:
        return ModelFacts(
            model=self._name, revision=self._revision, context_tokens=self._context_tokens()
        )

    def _truncated(self, texts: Sequence[str]) -> frozenset[int]:
        """Pozice textů, které mají víc tokenů, než model přijme; ten je zkracuje mlčky."""
        limit = self._context_tokens()
        token_ids = self._model.tokenizer(list(texts), truncation=False)[TOKEN_IDS_KEY]
        return frozenset(
            position for position, tokens in enumerate(token_ids) if len(tokens) > limit
        )

    def _context_tokens(self) -> int:
        limit = self._model.max_seq_length
        if limit is None:
            raise EmbeddingBackendError(f"Model {self._name} neuvádí délku kontextu.")
        return limit


def load(name: str, *, device: str | None) -> SentenceTransformersEncoder:
    """Načte model do procesu. Co v místní cache chybí, stáhne knihovna z Hugging Face.

    `device` je zařízení podle torch (`cpu`, `cuda`); bez něj si ho knihovna zvolí sama.
    """
    library = _library("sentence_transformers")
    try:
        model = library.SentenceTransformer(name, device=device)
    except OSError as error:
        # Chyby hubu (neznámý repozitář, nedostupná síť, chybějící soubor) jsou OSError.
        raise EmbeddingBackendError(f"Model {name} se nepodařilo načíst: {error}") from error
    return SentenceTransformersEncoder(model, name=name, revision=_cached_revision(name))


def library_version() -> str:
    """Verze knihovny a torch pod ní; rychlost i výsledky závisejí na obou."""
    library, torch = _library("sentence_transformers"), _library("torch")
    return f"{library.__version__} (torch {torch.__version__})"


def _cached_revision(name: str) -> str:
    """Revize, kterou knihovna načetla: jméno adresáře se snímkem modelu v cache hubu."""
    hub = _library("huggingface_hub")
    cached_file = hub.try_to_load_from_cache(name, REVISION_PROBE_FILE)
    # Vedle cesty vrací hub None a značku „soubor v repozitáři není“.
    if not isinstance(cached_file, str):
        raise EmbeddingBackendError(
            f"Revizi modelu {name} nejde zjistit: v cache Hugging Face není. "
            "Model musí být zadaný jménem repozitáře, ne cestou k adresáři."
        )
    return Path(cached_file).parent.name


def _library(name: str) -> ModuleType:
    """Knihovny backendu jsou volitelná závislost, importují se až při jeho použití."""
    try:
        return importlib.import_module(name)
    except ImportError as error:
        raise EmbeddingBackendError(
            f"Backend {BACKEND} potřebuje knihovnu {name}, která není nainstalovaná. "
            f"Doinstaluj ji: {INSTALL_COMMAND}"
        ) from error
