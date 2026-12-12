"""Stahování balíků Formexu z Cellaru do cache."""

from __future__ import annotations

import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import pytest

from conftest import FakeCellar
from eurlex_download import FormexDownloader, FormexUnavailableError
from eurlex_model import CellarError
from http_download import DownloadError, HttpResponse, Opener

PACKAGE = b"PK zip Formexu"


def test_cached_package_is_not_downloaded_again(cellar: FakeCellar, tmp_path: Path) -> None:
    cellar.publish("32014R0910", PACKAGE)
    downloader = FormexDownloader(cellar.urlopen, tmp_path)
    downloader.package("32014R0910")

    path = downloader.package("32014R0910")

    assert path.read_bytes() == PACKAGE
    assert cellar.requested == ["32014R0910"]


def test_package_is_asked_for_as_formex_in_czech_by_celex(
    cellar: FakeCellar, tmp_path: Path
) -> None:
    cellar.publish("02014R0910-20241018", PACKAGE)

    FormexDownloader(cellar.urlopen, tmp_path).package("02014R0910-20241018")

    (request,) = cellar.requests
    assert request.full_url == "https://publications.europa.eu/resource/celex/02014R0910-20241018"
    assert request.get_header("Accept") == "application/zip;mtype=fmx4"
    assert request.get_header("Accept-language") == "ces"


def test_document_without_czech_formex_is_unavailable(cellar: FakeCellar, tmp_path: Path) -> None:
    with pytest.raises(FormexUnavailableError, match="32002L0058"):
        FormexDownloader(cellar.urlopen, tmp_path).package("32002L0058")

    assert list(tmp_path.iterdir()) == []


def test_document_without_czech_expression_is_unavailable(
    cellar: FakeCellar, tmp_path: Path
) -> None:
    cellar.publish_without_czech("02022L2555-20221227")

    with pytest.raises(FormexUnavailableError, match="02022L2555-20221227"):
        FormexDownloader(cellar.urlopen, tmp_path).package("02022L2555-20221227")


def failing_opener(error: OSError) -> Opener:
    def opener(request: urllib.request.Request, /, *, timeout: float) -> HttpResponse:
        raise error

    return opener


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError(
            "https://publications.europa.eu", 503, "Service Unavailable", Message(), None
        ),
        urllib.error.URLError("Name or service not known"),
    ],
    ids=["server error", "unreachable"],
)
def test_failed_download_names_the_document(tmp_path: Path, error: OSError) -> None:
    with pytest.raises(DownloadError, match="32014R0910"):
        FormexDownloader(failing_opener(error), tmp_path).package("32014R0910")


def test_package_over_the_size_limit_is_refused(cellar: FakeCellar, tmp_path: Path) -> None:
    cellar.publish("32014R0910", PACKAGE)
    downloader = FormexDownloader(cellar.urlopen, tmp_path, max_package_bytes=len(PACKAGE) - 1)

    with pytest.raises(DownloadError, match="32014R0910"):
        downloader.package("32014R0910")

    assert list(tmp_path.iterdir()) == []


def test_downloader_refuses_a_celex_that_is_not_a_file_name(
    cellar: FakeCellar, tmp_path: Path
) -> None:
    with pytest.raises(CellarError, match="není číslo CELEX"):
        FormexDownloader(cellar.urlopen, tmp_path / "cache").package("../32014R0910")

    assert cellar.requests == []
