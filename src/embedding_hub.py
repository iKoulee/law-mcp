"""Co mají společné backendy, které berou model z repozitáře na Hugging Face."""

from __future__ import annotations

from pathlib import Path

from embedding import EmbeddingBackendError


def refuse_directory(name: str) -> None:
    """Model z adresáře nemá revizi, takže by nešlo ověřit, že databázi čte týž model."""
    if Path(name).is_dir():
        raise EmbeddingBackendError(
            f"Model {name} je adresář a jeho revize nejde zjistit. "
            "Model musí být zadaný jménem repozitáře, ne cestou k adresáři."
        )
