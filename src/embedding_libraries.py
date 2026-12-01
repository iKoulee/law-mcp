"""Volitelné knihovny backendů, které běží v procesu.

Přinášejí velké závislosti (torch, ONNX Runtime), proto nejsou mezi povinnými
a importují se až ve chvíli, kdy se backend opravdu použije.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from types import ModuleType

from embedding import EmbeddingBackendError


@dataclass(frozen=True)
class OptionalLibraries:
    """Knihovny jednoho backendu a příkaz, kterým se doinstalují."""

    backend: str
    install_command: str

    def load(self, name: str) -> ModuleType:
        try:
            return importlib.import_module(name)
        except ImportError as error:
            raise EmbeddingBackendError(
                f"Backend {self.backend} potřebuje knihovnu {name}, která není nainstalovaná. "
                f"Doinstaluj ji: {self.install_command}"
            ) from error
