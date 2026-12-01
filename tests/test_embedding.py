"""Testy společné obálky embedderu: prefixy dotazu a dokumentu nad libovolným encoderem."""

from __future__ import annotations

from conftest import FakeEncoder, fake_vector
from embedding import PrefixingEmbedder


def test_embed_documents_returns_one_vector_per_text_in_the_given_order() -> None:
    embedder = PrefixingEmbedder(FakeEncoder())

    encoding = embedder.embed_documents(["první", "druhý"])

    assert encoding.vectors == [fake_vector("první"), fake_vector("druhý")]


def test_embed_documents_puts_the_document_prefix_before_every_text() -> None:
    encoder = FakeEncoder()
    embedder = PrefixingEmbedder(encoder, document_prefix="passage: ")

    embedder.embed_documents(["první", "druhý"])

    assert encoder.batches == [["passage: první", "passage: druhý"]]


def test_embed_query_returns_the_vector_of_the_query_with_its_prefix() -> None:
    embedder = PrefixingEmbedder(FakeEncoder(), query_prefix="query: ", document_prefix="x")

    assert embedder.embed_query("promlčení") == fake_vector("query: promlčení")


def test_embed_documents_reports_the_texts_the_model_truncated() -> None:
    embedder = PrefixingEmbedder(FakeEncoder(context_chars=5))

    encoding = embedder.embed_documents(["krátký", "dlouhý text", "malý"])

    assert encoding.truncated == frozenset({0, 1})
