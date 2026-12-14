"""Testy modelu pro dotazy, který se načte při prvním hledání a po nečinnosti uvolní."""

from __future__ import annotations

import threading
import weakref
from datetime import timedelta

from conftest import FakeScheduler
from embedding import QueryEmbedder, Vector
from idle_embedder import (
    IdleRelease,
    IdleReleasingEmbedder,
    ThreadScheduler,
    release_freed_memory,
)

IDLE = timedelta(minutes=15)


class StubEmbedder:
    def embed_query(self, text: str) -> Vector:
        return [float(len(text))]


class CountingConnector:
    """Připojí model a počítá, kolikrát."""

    def __init__(self) -> None:
        self.connections = 0

    def __call__(self) -> QueryEmbedder:
        self.connections += 1
        return StubEmbedder()


def releasing(scheduler: FakeScheduler) -> IdleRelease:
    return IdleRelease(after=IDLE, scheduler=scheduler, release_memory=lambda: None)


def test_model_is_connected_at_the_first_use_and_then_kept() -> None:
    connect = CountingConnector()
    embedder = IdleReleasingEmbedder(connect)

    assert connect.connections == 0
    first = embedder()
    second = embedder()

    assert connect.connections == 1
    assert first is second


def test_model_is_connected_again_after_it_was_released_for_idleness() -> None:
    connect = CountingConnector()
    scheduler = FakeScheduler()
    embedder = IdleReleasingEmbedder(connect, releasing(scheduler))
    embedder()

    scheduler.fire_last()
    embedder()

    assert connect.connections == 2
    assert scheduler.timers[0].delay == IDLE


def test_each_use_starts_the_idle_time_again() -> None:
    scheduler = FakeScheduler()
    embedder = IdleReleasingEmbedder(CountingConnector(), releasing(scheduler))

    embedder()
    embedder()

    assert [timer.cancelled for timer in scheduler.timers] == [True, False]


def test_a_release_overtaken_by_a_later_use_keeps_the_model() -> None:
    # Časovač, který už běžel, když přišlo další hledání, zrušení nezastaví.
    connect = CountingConnector()
    scheduler = FakeScheduler()
    embedder = IdleReleasingEmbedder(connect, releasing(scheduler))
    embedder()
    embedder()

    scheduler.timers[0].action()
    embedder()

    assert connect.connections == 1


def test_released_model_returns_its_memory() -> None:
    returns: list[str] = []
    scheduler = FakeScheduler()
    release = IdleRelease(
        after=IDLE, scheduler=scheduler, release_memory=lambda: returns.append("ok")
    )
    embedder = IdleReleasingEmbedder(CountingConnector(), release)
    embedder()

    scheduler.fire_last()

    assert returns == ["ok"]


def test_thread_scheduler_runs_the_action_after_the_delay() -> None:
    done = threading.Event()

    ThreadScheduler().schedule(timedelta(milliseconds=10), done.set)

    assert done.wait(timeout=5)


class Node:
    def __init__(self) -> None:
        self.partner: Node | None = None


def test_freed_memory_includes_objects_held_only_by_reference_cycles() -> None:
    # Model drží cykly odkazů (moduly torch odkazují na rodiče); bez sběru by zůstaly v paměti.
    first, second = Node(), Node()
    first.partner, second.partner = second, first
    alive = weakref.ref(first)
    del first, second

    release_freed_memory()

    assert alive() is None
