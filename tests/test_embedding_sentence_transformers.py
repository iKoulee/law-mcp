"""Testy encoderu nad sentence-transformers. Model nahrazuje `FakeSentenceModel` z conftest.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from conftest import FakeSentenceModel, FakeSentenceTransformers, fake_vector
from embedding import EmbeddingBackendError, ModelFacts
from embedding_sentence_transformers import SentenceTransformersEncoder, library_version, load

BGE = "BAAI/bge-m3"
BGE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def encoder_over(model: FakeSentenceModel) -> SentenceTransformersEncoder:
    return SentenceTransformersEncoder(model, name=BGE, revision=BGE_REVISION)


def test_encode_returns_the_vectors_in_the_order_of_the_texts() -> None:
    encoder = encoder_over(FakeSentenceModel())

    encoding = encoder.encode(["první", "druhý"])

    assert encoding.vectors == [fake_vector("první"), fake_vector("druhý")]
    assert encoding.truncated == frozenset()


def test_encode_switches_off_the_default_prompt_of_the_model() -> None:
    model = FakeSentenceModel()

    encoder_over(model).encode(["Kupní smlouva"])

    assert model.encoded == [["Kupní smlouva"]]
    assert model.prompts == [""]


def test_encode_reports_the_texts_the_model_truncates_to_its_context() -> None:
    model = FakeSentenceModel(max_seq_length=10)
    long_text = "a" * 11

    encoding = encoder_over(model).encode(["krátký", long_text, "a" * 10])

    assert encoding.truncated == frozenset({1})
    assert encoding.vectors[1] == fake_vector(long_text[:10])


def test_encode_gives_long_texts_to_the_model_in_smaller_batches() -> None:
    model = FakeSentenceModel(max_seq_length=8192)
    long_lease, long_purchase = "n" * 3000, "k" * 3000
    texts = ["krátký", long_lease, "malý", long_purchase]

    encoding = encoder_over(model).encode(texts)

    assert model.encoded == [[long_lease], [long_purchase], ["krátký", "malý"]]
    assert encoding.vectors == [fake_vector(text) for text in texts]


def test_encode_batches_a_text_over_the_context_by_what_the_model_keeps_of_it() -> None:
    model = FakeSentenceModel(max_seq_length=512)
    texts = ["a" * 5000, "b" * 5000]

    encoder_over(model).encode(texts)

    assert model.encoded == [texts]


def test_encode_reports_a_failure_of_the_model_as_a_backend_error() -> None:
    model = FakeSentenceModel()
    model.failure = RuntimeError("CUDA out of memory")

    with pytest.raises(
        EmbeddingBackendError, match="Model BAAI/bge-m3 embedding nedokončil: CUDA out of memory"
    ):
        encoder_over(model).encode(["text"])


def test_describe_gives_the_name_the_revision_and_the_context_of_the_model() -> None:
    encoder = encoder_over(FakeSentenceModel(max_seq_length=8192))

    assert encoder.describe() == ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=8192)


def test_describe_refuses_a_model_that_does_not_state_its_context() -> None:
    encoder = encoder_over(FakeSentenceModel(max_seq_length=None))

    with pytest.raises(EmbeddingBackendError, match="BAAI/bge-m3 neuvádí délku kontextu"):
        encoder.describe()


def test_load_describes_the_model_by_the_commit_the_hub_resolved(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    encoder = load(BGE, device=None)

    assert encoder.describe() == ModelFacts(model=BGE, revision=BGE_REVISION, context_tokens=8192)


def test_load_pins_the_model_to_the_commit_it_resolved(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    load(BGE, device=None)

    assert sentence_transformers.loaded_revisions == [BGE_REVISION]


def test_load_puts_the_model_on_the_requested_device(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    load(BGE, device="cpu")

    assert sentence_transformers.loaded == [(BGE, "cpu")]


def test_load_reports_a_model_the_hub_does_not_have_as_a_backend_error(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    with pytest.raises(EmbeddingBackendError, match=r"neznamy/model .*Repository Not Found"):
        load("neznamy/model", device=None)


def test_load_reports_a_device_torch_does_not_know_as_a_backend_error(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    with pytest.raises(EmbeddingBackendError, match=r"Model BAAI/bge-m3 .*Expected one of"):
        load(BGE, device="cdua")


def test_load_reports_cuda_missing_in_torch_as_a_backend_error(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    sentence_transformers.cuda_available = False

    with pytest.raises(EmbeddingBackendError, match="Torch not compiled with CUDA enabled"):
        load(BGE, device="cuda")


def test_load_refuses_a_model_whose_revision_neither_the_hub_nor_the_cache_knows(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    sentence_transformers.online = False
    sentence_transformers.cached.discard((None, BGE))

    with pytest.raises(EmbeddingBackendError, match="Revizi modelu BAAI/bge-m3 nejde zjistit"):
        load(BGE, device=None)


def test_load_finds_the_revision_offline_in_the_cache_of_sentence_transformers(
    sentence_transformers: FakeSentenceTransformers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SENTENCE_TRANSFORMERS_HOME", "/st-cache")
    sentence_transformers.online = False
    sentence_transformers.cached = {("/st-cache", BGE)}

    encoder = load(BGE, device=None)

    assert encoder.describe().revision == BGE_REVISION


def test_load_refuses_a_model_given_as_a_directory_before_loading_it(
    sentence_transformers: FakeSentenceTransformers, tmp_path: Path
) -> None:
    with pytest.raises(EmbeddingBackendError, match="jménem repozitáře, ne cestou k adresáři"):
        load(str(tmp_path), device=None)

    assert sentence_transformers.loaded == []


def test_load_says_how_to_install_the_library_when_it_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    with pytest.raises(EmbeddingBackendError, match="uv sync --extra sentence-transformers"):
        load(BGE, device=None)


def test_library_version_names_sentence_transformers_and_torch(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    sentence_transformers.version = "6.3.0"
    sentence_transformers.torch_version = "2.15.0+cu132"

    assert library_version() == "6.3.0 (torch 2.15.0+cu132)"
