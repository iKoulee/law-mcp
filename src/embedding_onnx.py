"""Embedding v procesu bez torch: `OnnxEncoder` nad ONNX Runtime a knihovnou tokenizers."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Protocol

import numpy as np
import numpy.typing as npt

from embedding import EmbeddingBackendError, Encoding, ModelFacts, Vector
from embedding_batching import DEFAULT_LIMITS, plan_batches
from embedding_hub import refuse_directory
from embedding_libraries import OptionalLibraries

BACKEND = "onnx"

INPUT_IDS = "input_ids"
ATTENTION_MASK = "attention_mask"
GRAPH_INPUTS = (INPUT_IDS, ATTENTION_MASK)
# Výstup, do kterého export modelu zahrnul i pooling; bez něj by ho encoder musel znát sám.
SENTENCE_OUTPUT = "sentence_embedding"

# Soubory repozitáře modelu na Hugging Face, ze kterých se model skládá.
MODEL_FILE = "onnx/model.onnx"
TOKENIZER_FILE = "onnx/tokenizer.json"
SPECIAL_TOKENS_FILE = "onnx/special_tokens_map.json"
PAD_TOKEN_SETTING = "pad_token"
CONTEXT_FILE = "sentence_bert_config.json"
CONTEXT_SETTING = "max_seq_length"
REQUIRED_FILES = (MODEL_FILE, TOKENIZER_FILE, SPECIAL_TOKENS_FILE, CONTEXT_FILE)
# Vedle grafu leží v adresáři i jeho váhy, proto se stahuje celý.
SNAPSHOT_FILES = ("onnx/*", CONTEXT_FILE)
CPU_PROVIDER = "CPUExecutionProvider"
CPU_DEVICE = "cpu"

_LIBRARIES = OptionalLibraries(backend=BACKEND, install_command="uv sync --extra onnx")

type TokenIds = npt.NDArray[np.int64]


class TokenEncoding(Protocol):
    """Co encoder potřebuje z `tokenizers.Encoding`."""

    @property
    def ids(self) -> Sequence[int]: ...

    @property
    def overflowing(self) -> Sequence[object]: ...


class Tokenizer(Protocol):
    """Co encoder potřebuje z `tokenizers.Tokenizer`."""

    def encode_batch(self, input: Sequence[str]) -> Sequence[TokenEncoding]: ...


class LoadedTokenizer(Tokenizer, Protocol):
    """Co z `tokenizers.Tokenizer` potřebuje navíc `load`, aby ho pro encoder nastavil."""

    def enable_truncation(self, max_length: int) -> None: ...

    def no_padding(self) -> None: ...

    def token_to_id(self, token: str) -> int | None: ...


class InferenceSession(Protocol):
    """Co encoder potřebuje z `onnxruntime.InferenceSession`."""

    def run(
        self, output_names: Sequence[str], input_feed: Mapping[str, TokenIds]
    ) -> Sequence[npt.NDArray[np.floating]]: ...


@dataclass(frozen=True)
class OnnxModel:
    """Načtený model: graf, jeho tokenizér a token, kterým se dávka doplňuje na stejnou délku.

    Tokenizér zkracuje na kontext modelu, zbytek textu hlásí v `overflowing` a nedoplňuje výplň.
    """

    session: InferenceSession
    tokenizer: Tokenizer
    pad_id: int


class OnnxEncoder:
    """Embeduje texty jedním modelem ve formátu ONNX."""

    def __init__(self, model: OnnxModel, facts: ModelFacts) -> None:
        self._model = model
        self._facts = facts

    def encode(self, texts: Sequence[str]) -> Encoding:
        """Embeduje texty po dávkách podle délky a vrátí vektory v pořadí vstupu."""
        encodings = self._model.tokenizer.encode_batch(list(texts))
        token_ids = [encoding.ids for encoding in encodings]
        vectors: dict[int, Vector] = {}
        for batch in plan_batches([len(ids) for ids in token_ids], DEFAULT_LIMITS):
            embedded = self._embed([token_ids[position] for position in batch])
            vectors.update(zip(batch, embedded, strict=True))
        return Encoding(
            vectors=[vectors[position] for position in range(len(texts))],
            truncated=frozenset(
                position for position, encoding in enumerate(encodings) if encoding.overflowing
            ),
        )

    def describe(self) -> ModelFacts:
        return self._facts

    def _embed(self, token_ids: Sequence[Sequence[int]]) -> list[Vector]:
        input_ids, attention_mask = self._padded(token_ids)
        try:
            (embeddings,) = self._model.session.run(
                [SENTENCE_OUTPUT], {INPUT_IDS: input_ids, ATTENTION_MASK: attention_mask}
            )
        except Exception as error:
            # ONNX Runtime hlásí nedostatek paměti i chybu grafu výjimkami,
            # které nemají jiného společného předka než Exception.
            raise EmbeddingBackendError(
                f"Model {self._facts.model} embedding nedokončil: {error}"
            ) from error
        vectors: list[Vector] = embeddings.tolist()
        return vectors

    def _padded(self, token_ids: Sequence[Sequence[int]]) -> tuple[TokenIds, TokenIds]:
        """Tokeny dávky doplněné na délku nejdelšího textu a maska, která výplň skrývá."""
        width = max(len(ids) for ids in token_ids)
        input_ids = np.full((len(token_ids), width), self._model.pad_id, dtype=np.int64)
        attention_mask = np.zeros((len(token_ids), width), dtype=np.int64)
        for row, ids in enumerate(token_ids):
            input_ids[row, : len(ids)] = ids
            attention_mask[row, : len(ids)] = 1
        return input_ids, attention_mask


def load(name: str, *, device: str | None, revision: str | None = None) -> OnnxEncoder:
    """Načte model do procesu. Co v místní cache chybí, stáhne se z Hugging Face.

    `revision` je commit, větev nebo značka; bez ní se načte nejnovější commit.
    """
    if device not in (None, CPU_DEVICE):
        raise EmbeddingBackendError(f"Backend {BACKEND} běží jen na CPU, ne na {device}.")
    refuse_directory(name)
    # Knihovna se ověřuje dřív, než se začne stahovat model.
    runtime = _LIBRARIES.load("onnxruntime")
    snapshot = _snapshot(name, revision)
    _require_files(name, snapshot)
    session = _session(runtime, name, snapshot / MODEL_FILE)
    context_tokens = _context_tokens(name, snapshot)
    tokenizer = _tokenizer(name, snapshot / TOKENIZER_FILE, context_tokens)
    # Revize je jméno adresáře se snímkem repozitáře v cache hubu.
    facts = ModelFacts(model=name, revision=snapshot.name, context_tokens=context_tokens)
    model = OnnxModel(
        session=session, tokenizer=tokenizer, pad_id=_pad_id(name, snapshot, tokenizer)
    )
    return OnnxEncoder(model, facts)


def library_version() -> str:
    return str(_LIBRARIES.load("onnxruntime").__version__)


def _snapshot(name: str, revision: str | None) -> Path:
    """Adresář se soubory modelu v cache hubu."""
    hub = _LIBRARIES.load("huggingface_hub")
    try:
        return Path(
            hub.snapshot_download(name, revision=revision, allow_patterns=list(SNAPSHOT_FILES))
        )
    except (OSError, ValueError) as error:
        # Hub hlásí neznámý repozitář a nedostupnou síť jako OSError, nečitelné jméno ValueError.
        raise EmbeddingBackendError(f"Model {name} se nepodařilo načíst: {error}") from error


def _require_files(name: str, snapshot: Path) -> None:
    for file in REQUIRED_FILES:
        if not (snapshot / file).exists():
            raise EmbeddingBackendError(
                f"Model {name} nemá soubor {file}: v repozitáři na Hugging Face chybí, "
                f"nebo se nestáhl. Backend {BACKEND} ho bez něj nenačte."
            )


def _session(runtime: ModuleType, name: str, model_path: Path) -> InferenceSession:
    try:
        session = runtime.InferenceSession(str(model_path), providers=[CPU_PROVIDER])
    except Exception as error:
        # Výjimky ONNX Runtime nemají jiného společného předka než Exception.
        raise EmbeddingBackendError(f"Model {name} se nepodařilo načíst: {error}") from error
    _require_inputs(name, [graph_input.name for graph_input in session.get_inputs()])
    _require_sentence_output(name, [output.name for output in session.get_outputs()])
    typed_session: InferenceSession = session
    return typed_session


def _require_inputs(name: str, inputs: Sequence[str]) -> None:
    """ONNX Runtime odmítne chybějící vstup i vstup, který graf nezná; proto musí sedět přesně."""
    if set(inputs) != set(GRAPH_INPUTS):
        raise EmbeddingBackendError(
            f"Model {name} čeká vstupy {', '.join(inputs)}; "
            f"encoder posílá {' a '.join(GRAPH_INPUTS)}."
        )


def _require_sentence_output(name: str, outputs: Sequence[str]) -> None:
    if SENTENCE_OUTPUT not in outputs:
        raise EmbeddingBackendError(
            f"Model {name} nemá výstup {SENTENCE_OUTPUT} (má {', '.join(outputs)}); "
            "pooling by musel dělat encoder."
        )


def _tokenizer(name: str, tokenizer_path: Path, context_tokens: int) -> LoadedTokenizer:
    """Tokenizér modelu nastavený tak, jak ho encoder čeká.

    Zkracuje na kontext modelu a zbytek textu ohlásí; výplň dělá encoder sám.
    """
    library = _LIBRARIES.load("tokenizers")
    try:
        tokenizer: LoadedTokenizer = library.Tokenizer.from_file(str(tokenizer_path))
    except Exception as error:
        # Knihovna tokenizers hlásí nečitelný soubor holou Exception.
        raise EmbeddingBackendError(f"Model {name} se nepodařilo načíst: {error}") from error
    tokenizer.enable_truncation(max_length=context_tokens)
    tokenizer.no_padding()
    return tokenizer


def _pad_id(name: str, snapshot: Path, tokenizer: LoadedTokenizer) -> int:
    pad_token = _setting(name, snapshot, SPECIAL_TOKENS_FILE, PAD_TOKEN_SETTING)
    # Token bývá zapsaný jako text, nebo jako objekt s textem v poli `content`.
    content = pad_token.get("content") if isinstance(pad_token, dict) else pad_token
    if not isinstance(content, str):
        raise EmbeddingBackendError(
            f"Model {name} má v souboru {SPECIAL_TOKENS_FILE} údaj {PAD_TOKEN_SETTING} "
            f"{pad_token!r}, ve kterém není text tokenu."
        )
    pad_id = tokenizer.token_to_id(content)
    if pad_id is None:
        raise EmbeddingBackendError(f"Tokenizér modelu nezná svůj výplňový token {content!r}.")
    return pad_id


def _context_tokens(name: str, snapshot: Path) -> int:
    context_tokens = _setting(name, snapshot, CONTEXT_FILE, CONTEXT_SETTING)
    if not isinstance(context_tokens, int):
        raise EmbeddingBackendError(
            f"Model {name} má v souboru {CONTEXT_FILE} údaj {CONTEXT_SETTING} "
            f"{context_tokens!r}, který není celé číslo."
        )
    return context_tokens


def _setting(name: str, snapshot: Path, file: str, key: str) -> object:
    """Údaj ze souboru JSON ve snímku modelu."""
    settings = _json(name, snapshot, file)
    if key not in settings:
        raise EmbeddingBackendError(
            f"Model {name} nemá v souboru {file} údaj {key}. Backend {BACKEND} ho bez něj nenačte."
        )
    return settings[key]


def _json(name: str, snapshot: Path, file: str) -> dict[str, object]:
    try:
        content: dict[str, object] = json.loads((snapshot / file).read_text(encoding="utf-8"))
    except ValueError as error:
        # ValueError je chyba zápisu JSON i chyba kódování souboru.
        raise EmbeddingBackendError(
            f"Soubor {file} modelu {name} nejde přečíst: {error}"
        ) from error
    return content
