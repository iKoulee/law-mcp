"""Testy chunku jednotky znění, společného všem zdrojům."""

from __future__ import annotations

import hashlib
from typing import Any

from chunk import FOOTNOTES_HEADING, UnitChunk


def unit_chunk(**fields: Any) -> UnitChunk:
    values: dict[str, Any] = {
        "id": "akt/zneni/cl_5",
        "number": "5",
        "heading": "Předmět",
        "text": "(1) Text článku.",
        "breadcrumb": "HLAVA I",
        "source": "test",
        "label": "Čl. 5",
    }
    return UnitChunk(**(values | fields))


def test_embed_text_has_breadcrumb_group_heading_label_with_heading_and_text() -> None:
    chunk = unit_chunk(group_heading="Obecná ustanovení")

    assert chunk.to_embed_text() == "HLAVA I\nObecná ustanovení\nČl. 5 – Předmět\n(1) Text článku."


def test_embed_text_ends_with_the_referenced_footnotes() -> None:
    chunk = unit_chunk(breadcrumb="", heading="", footnotes=["1) Poznámka."])

    assert chunk.to_embed_text() == f"Čl. 5\n(1) Text článku.\n{FOOTNOTES_HEADING}\n1) Poznámka."


def test_sealed_chunk_carries_the_hash_of_its_embed_text() -> None:
    chunk = unit_chunk()

    sealed = chunk.sealed()

    assert sealed.content_hash == hashlib.sha256(chunk.to_embed_text().encode()).hexdigest()
    assert sealed.to_embed_text() == chunk.to_embed_text()
