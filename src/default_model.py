"""Výchozí embedding model projektu a revize, ve kterých byly modely změřeny.

Model a běhové prostředí vybralo měření (docs/esbirka-integration.md, Výsledky
měření). Indexer, aktualizace i stavba image ho připojují stejně, takže index
odpovídá měření i poté, co hub nabídne novější commit.
"""

from __future__ import annotations

from collections.abc import Mapping

import embedding_sentence_transformers
from embedding_backends import ModelChoice

DEFAULT_BACKEND = embedding_sentence_transformers.BACKEND
DEFAULT_MODEL = "BAAI/bge-m3"
# Revize, ve které byl model změřen. Bez zadané revize se model načte v ní.
MEASURED_REVISIONS: Mapping[str, str] = {DEFAULT_MODEL: "5617a9f61b028005a4858fdac845db406aefb181"}


def model_choice(backend: str, model: str, revision: str | None = None) -> ModelChoice:
    """Model k připojení: v zadané revizi, jinak ve změřené, jinak v nejnovější."""
    return ModelChoice(
        backend=backend, model=model, revision=revision or MEASURED_REVISIONS.get(model)
    )
