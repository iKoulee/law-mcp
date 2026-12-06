"""Testy srovnávání českého textu bez ohledu na velikost písmen a diakritiku."""

from __future__ import annotations

from czech_text import fold


def test_fold_ignores_case_diacritics_and_extra_whitespace() -> None:
    assert fold("  Občanský   ZÁKONÍK ") == "obcansky zakonik"
