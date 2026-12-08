"""
Uloží výchozí embedding model do místní cache, aby ho indexer a server načetly bez sítě.

Model se připojí stejně jako v indexeru (ve změřené revizi), takže v cache je
přesně ten commit, který pak server podle manifestu databáze hledá. Slouží stavbě
image (SENTENCE_TRANSFORMERS_HOME určuje, kam se model uloží).

Použití:
    python src/fetch_model.py
"""

from __future__ import annotations

import sys

import embedding_backends
from default_model import DEFAULT_BACKEND, DEFAULT_MODEL, model_choice
from embedding import EmbeddingBackendError
from embedding_backends import BackendSettings

# Stažení modelu GPU nepotřebuje a stavba image ho nemá.
DEVICE = "cpu"


def main() -> None:
    try:
        model = embedding_backends.connect(
            model_choice(DEFAULT_BACKEND, DEFAULT_MODEL), BackendSettings(device=DEVICE)
        )
    except EmbeddingBackendError as error:
        print(f"Chyba: {error}", file=sys.stderr)
        sys.exit(1)
    profile = model.profile
    print(
        f"Model {profile.model} v revizi {profile.revision} ({profile.backend}): "
        f"{profile.dimensions} dimenzí, kontext {profile.context_tokens} tokenů"
    )


if __name__ == "__main__":
    main()
