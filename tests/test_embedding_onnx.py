"""Testy encoderu nad ONNX Runtime. Model a tokenizér nahrazují náhrady z conftest.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from conftest import (
    FAKE_PAD_ID,
    FakeOnnxLibraries,
    FakeOnnxRuntimeError,
    FakeOnnxSession,
    FakeTokenizer,
    fake_vector,
)
from embedding import EmbeddingBackendError, ModelFacts
from embedding_onnx import OnnxEncoder, OnnxModel, library_version, load

BGE = "BAAI/bge-m3"
BGE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def encoder_over(session: FakeOnnxSession, context_tokens: int = 8192) -> OnnxEncoder:
    """Encoder nad tokenizérem nastaveným tak, jak ho nastavuje `load`."""
    tokenizer = FakeTokenizer()
    tokenizer.enable_truncation(max_length=context_tokens)
    tokenizer.no_padding()
    model = OnnxModel(session=session, tokenizer=tokenizer, pad_id=FAKE_PAD_ID)
    facts = ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=context_tokens)
    return OnnxEncoder(model, facts)


def test_encoder_leaves_the_tokenizer_it_is_given_as_it_was() -> None:
    tokenizer = FakeTokenizer()
    model = OnnxModel(session=FakeOnnxSession(), tokenizer=tokenizer, pad_id=FAKE_PAD_ID)

    OnnxEncoder(model, ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=10))

    assert tokenizer.max_length is None
    assert tokenizer.pads


def test_encode_returns_the_sentence_embeddings_in_the_order_of_the_texts() -> None:
    session = FakeOnnxSession()

    encoding = encoder_over(session).encode(["první", "druhý text"])

    assert encoding.vectors == [fake_vector("první"), fake_vector("druhý text")]
    assert encoding.truncated == frozenset()
    assert session.requested == [["sentence_embedding"]]


def test_encode_pads_the_batch_to_its_longest_text_and_masks_the_padding() -> None:
    session = FakeOnnxSession()

    encoder_over(session).encode(["ab", "a"])

    (feed,) = session.feeds
    assert feed["input_ids"].tolist()[1][-1] == FAKE_PAD_ID
    assert feed["attention_mask"].tolist() == [[1, 1, 1, 1], [1, 1, 1, 0]]


def test_encode_reports_the_texts_truncated_to_the_context_of_the_model() -> None:
    session = FakeOnnxSession()
    long_text = "a" * 20

    encoding = encoder_over(session, context_tokens=10).encode(["krátký", long_text])

    assert encoding.truncated == frozenset({1})
    assert encoding.vectors[1] == fake_vector(long_text[:8])


def test_encode_gives_long_texts_to_the_model_in_smaller_batches() -> None:
    session = FakeOnnxSession()
    long_lease, long_purchase = "n" * 3000, "k" * 3000
    texts = ["krátký", long_lease, "malý", long_purchase]

    encoding = encoder_over(session).encode(texts)

    assert [FakeOnnxSession.texts(feed) for feed in session.feeds] == [
        [long_lease],
        [long_purchase],
        ["krátký", "malý"],
    ]
    assert encoding.vectors == [fake_vector(text) for text in texts]


def test_encode_reports_a_failure_of_the_graph_as_a_backend_error() -> None:
    session = FakeOnnxSession()
    session.failure = FakeOnnxRuntimeError("RUNTIME_EXCEPTION : Failed to allocate memory")

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 embedding nedokončil: RUNTIME_EXCEPTION : Failed to allocate",
    ):
        encoder_over(session).encode(["text"])


def test_describe_gives_the_facts_the_model_was_loaded_with() -> None:
    encoder = encoder_over(FakeOnnxSession())

    assert encoder.describe() == ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=8192)


def test_load_describes_the_model_by_its_snapshot_in_the_hub_cache(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    encoder = load(BGE, device=None)

    assert encoder.describe() == ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=8192)


def test_load_takes_the_snapshot_of_the_given_revision(onnx_libraries: FakeOnnxLibraries) -> None:
    older_commit = "0123456789abcdef0123456789abcdef01234567"

    encoder = load(BGE, device=None, revision=older_commit)

    assert encoder.describe().revision == older_commit


def test_load_runs_the_graph_of_the_snapshot_on_the_cpu(onnx_libraries: FakeOnnxLibraries) -> None:
    load(BGE, device="cpu")

    assert onnx_libraries.sessions == [
        (str(onnx_libraries.snapshot / "onnx" / "model.onnx"), ["CPUExecutionProvider"])
    ]
    assert onnx_libraries.downloads == [(BGE, ["onnx/*", "sentence_bert_config.json"])]


def test_loaded_model_embeds_with_its_tokenizer_and_padding_token(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    encoding = load(BGE, device=None).encode(["ab", "a"])

    assert encoding.vectors == [fake_vector("ab"), fake_vector("a")]
    assert onnx_libraries.session.feeds[0]["input_ids"].tolist()[1][-1] == FAKE_PAD_ID


def test_load_refuses_a_device_other_than_the_cpu(onnx_libraries: FakeOnnxLibraries) -> None:
    with pytest.raises(EmbeddingBackendError, match="Backend onnx běží jen na CPU, ne na cuda"):
        load(BGE, device="cuda")


def test_load_refuses_a_repository_without_an_onnx_model(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    (onnx_libraries.snapshot / "onnx" / "model.onnx").unlink()

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 nemá soubor onnx/model\.onnx",
    ):
        load(BGE, device=None)


def test_load_refuses_a_graph_that_does_not_pool_the_sentence_embedding(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    onnx_libraries.session.outputs = ["last_hidden_state"]

    with pytest.raises(
        EmbeddingBackendError, match=r"nemá výstup sentence_embedding.*last_hidden_state"
    ):
        load(BGE, device=None)


def test_load_reports_a_model_the_hub_does_not_have_as_a_backend_error(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    with pytest.raises(
        EmbeddingBackendError, match=r"Model neznamy/model se nepodařilo načíst: Repository Not"
    ):
        load("neznamy/model", device=None)


def test_load_says_how_to_install_the_library_when_it_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "onnxruntime", None)

    with pytest.raises(EmbeddingBackendError, match="uv sync --extra onnx"):
        load(BGE, device=None)


def test_library_version_names_onnx_runtime(onnx_libraries: FakeOnnxLibraries) -> None:
    onnx_libraries.version = "1.32.0"

    assert library_version() == "1.32.0"


def test_load_names_the_file_a_snapshot_lacks(onnx_libraries: FakeOnnxLibraries) -> None:
    (onnx_libraries.snapshot / "onnx" / "special_tokens_map.json").unlink()

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 nemá soubor onnx/special_tokens_map\.json",
    ):
        load(BGE, device=None)


def test_load_refuses_a_model_given_as_a_directory_before_asking_the_hub(
    onnx_libraries: FakeOnnxLibraries, tmp_path: Path
) -> None:
    with pytest.raises(EmbeddingBackendError, match="jménem repozitáře, ne cestou k adresáři"):
        load(str(tmp_path), device=None)

    assert onnx_libraries.downloads == []


def test_load_reports_a_name_the_hub_cannot_read_as_a_backend_error(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    with pytest.raises(EmbeddingBackendError, match=r"BAAI/bge m3 se nepodařilo načíst"):
        load("BAAI/bge m3", device=None)


def test_load_reports_a_graph_onnx_runtime_cannot_read_as_a_backend_error(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    onnx_libraries.session_failure = FakeOnnxRuntimeError("INVALID_PROTOBUF : Load model failed")

    with pytest.raises(
        EmbeddingBackendError, match=r"Model BAAI/bge-m3 se nepodařilo načíst: INVALID_PROTOBUF"
    ):
        load(BGE, device=None)


def test_load_reports_a_tokenizer_file_it_cannot_read_as_a_backend_error(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    # Knihovna tokenizers hlásí nečitelný soubor holou `Exception`.
    onnx_libraries.tokenizer_failure = Exception("expected value at line 1 column 1")

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 se nepodařilo načíst: expected value at line 1",
    ):
        load(BGE, device=None)


def test_load_names_the_setting_the_context_file_lacks(onnx_libraries: FakeOnnxLibraries) -> None:
    (onnx_libraries.snapshot / "sentence_bert_config.json").write_text("{}", encoding="utf-8")

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 nemá v souboru sentence_bert_config\.json údaj max_seq_length",
    ):
        load(BGE, device=None)


def test_load_names_the_padding_token_the_special_tokens_file_lacks(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    (onnx_libraries.snapshot / "onnx" / "special_tokens_map.json").write_text(
        "{}", encoding="utf-8"
    )

    with pytest.raises(
        EmbeddingBackendError,
        match=r"nemá v souboru onnx/special_tokens_map\.json údaj pad_token",
    ):
        load(BGE, device=None)


def test_load_names_the_settings_file_that_is_not_json(onnx_libraries: FakeOnnxLibraries) -> None:
    (onnx_libraries.snapshot / "sentence_bert_config.json").write_text("{", encoding="utf-8")

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Soubor sentence_bert_config\.json modelu BAAI/bge-m3 nejde přečíst",
    ):
        load(BGE, device=None)


def test_load_refuses_a_context_that_is_not_a_number_of_tokens(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    (onnx_libraries.snapshot / "sentence_bert_config.json").write_text(
        '{"max_seq_length": "dlouhý"}', encoding="utf-8"
    )

    with pytest.raises(
        EmbeddingBackendError,
        match=r"sentence_bert_config\.json údaj max_seq_length 'dlouhý', který není celé číslo",
    ):
        load(BGE, device=None)


def test_load_refuses_a_padding_token_written_without_its_text(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    (onnx_libraries.snapshot / "onnx" / "special_tokens_map.json").write_text(
        '{"pad_token": {"lstrip": false}}', encoding="utf-8"
    )

    with pytest.raises(
        EmbeddingBackendError,
        match=r"onnx/special_tokens_map\.json údaj pad_token .*, ve kterém není text tokenu",
    ):
        load(BGE, device=None)


def test_load_refuses_a_graph_that_needs_an_input_the_encoder_does_not_send(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    onnx_libraries.session.inputs = ["input_ids", "attention_mask", "token_type_ids"]

    with pytest.raises(
        EmbeddingBackendError,
        match=r"Model BAAI/bge-m3 čeká vstupy input_ids, attention_mask, token_type_ids",
    ):
        load(BGE, device=None)


def test_load_refuses_a_graph_without_an_input_the_encoder_sends(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    # ONNX Runtime odmítne i vstup, který graf nezná, ne jen chybějící.
    onnx_libraries.session.inputs = ["input_ids"]

    with pytest.raises(
        EmbeddingBackendError,
        match=r"čeká vstupy input_ids; encoder posílá input_ids a attention_mask",
    ):
        load(BGE, device=None)


def test_loaded_model_reports_the_texts_truncated_to_the_context_in_its_configuration(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    (onnx_libraries.snapshot / "sentence_bert_config.json").write_text(
        '{"max_seq_length": 10}', encoding="utf-8"
    )

    encoding = load(BGE, device=None).encode(["krátký", "a" * 20])

    assert encoding.truncated == frozenset({1})


def test_load_switches_off_the_padding_of_the_tokenizer(
    onnx_libraries: FakeOnnxLibraries,
) -> None:
    load(BGE, device=None)

    assert not onnx_libraries.tokenizer.pads
