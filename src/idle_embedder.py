"""Model pro dotazy, který se načte až při prvním hledání a po nečinnosti zase uvolní."""

from __future__ import annotations

import ctypes
import ctypes.util
import gc
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from embedding import QueryEmbedder


class Timer(Protocol):
    def cancel(self) -> None: ...


class Scheduler(Protocol):
    def schedule(self, delay: timedelta, action: Callable[[], None]) -> Timer: ...


class ThreadScheduler:
    """Spustí akci po zpoždění ve vlastním vlákně, které nebrání ukončení procesu."""

    def schedule(self, delay: timedelta, action: Callable[[], None]) -> Timer:
        timer = threading.Timer(delay.total_seconds(), action)
        timer.daemon = True
        timer.start()
        return timer


@dataclass(frozen=True)
class IdleRelease:
    """Po jak dlouhé nečinnosti se model uvolní, kdo to naplánuje a jak se vrátí paměť."""

    after: timedelta
    scheduler: Scheduler
    release_memory: Callable[[], None]


class IdleReleasingEmbedder:
    """Model pro dotazy se načte až při prvním hledání: trvá to a jiné nástroje ho nepotřebují.

    S `release` ho po nečinnosti zase uvolní, takže server mezi hledáními paměť modelu nedrží.
    """

    def __init__(
        self, connect: Callable[[], QueryEmbedder], release: IdleRelease | None = None
    ) -> None:
        self._connect = connect
        self._release = release
        self._embedder: QueryEmbedder | None = None
        self._timer: Timer | None = None
        self._uses = 0
        # Uvolnění běží ve vlákně časovače, hledání ve vlákně nástroje.
        self._lock = threading.Lock()

    def __call__(self) -> QueryEmbedder:
        with self._lock:
            if self._embedder is None:
                self._embedder = self._connect()
            if self._release is not None:
                self._restart_timer(self._release)
            return self._embedder

    def _restart_timer(self, release: IdleRelease) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._uses += 1
        use = self._uses
        self._timer = release.scheduler.schedule(
            release.after, lambda: self._release_model(release, use)
        )

    def _release_model(self, release: IdleRelease, use: int) -> None:
        """Uvolní model, jen když ho od naplánování nikdo nepoužil.

        Hledání, které model právě drží, ho dočte: odkaz na něj má samo.
        """
        with self._lock:
            if use != self._uses:
                return
            self._embedder = None
            self._timer = None
        release.release_memory()


def release_freed_memory() -> None:
    """Uklidí cykly odkazů uvolněného modelu a vrátí volnou paměť alokátoru systému.

    glibc drží uvolněnou paměť ve svých arénách, dokud mu `malloc_trim` neřekne, ať ji vrátí;
    jiná knihovna C tu funkci nemá a paměť vrací sama.
    """
    gc.collect()
    library = ctypes.util.find_library("c")
    if library is None:
        return
    trim = getattr(ctypes.CDLL(library), "malloc_trim", None)
    if trim is not None:
        trim(0)
