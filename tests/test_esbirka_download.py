import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import DUMP_PUBLISHED_AT, FakeDumpServer, FakeHttpResponse
from esbirka_download import DUMP_BASE_URL, DownloadSummary, download_dumps
from http_download import DownloadError

VERSIONS = "001PravniAktZneni.json.gz"
ACTS = "002PravniAkt.json.gz"


def write_dump(path: Path, payload: bytes, modified: datetime) -> None:
    path.write_bytes(payload)
    os.utime(path, (modified.timestamp(), modified.timestamp()))


def test_downloads_each_named_dump_into_the_directory(
    dump_server: FakeDumpServer, tmp_path: Path
) -> None:
    dump_server.publish(VERSIONS, b"versions")
    dump_server.publish(ACTS, b"acts")

    download_dumps(tmp_path, [VERSIONS, ACTS], dump_server.urlopen)

    assert dump_server.requested == [DUMP_BASE_URL + VERSIONS, DUMP_BASE_URL + ACTS]
    assert (tmp_path / VERSIONS).read_bytes() == b"versions"
    assert (tmp_path / ACTS).read_bytes() == b"acts"


def test_an_interrupted_transfer_fails_and_keeps_the_previous_dump(
    dump_server: FakeDumpServer, tmp_path: Path
) -> None:
    write_dump(tmp_path / VERSIONS, b"yesterday", modified=DUMP_PUBLISHED_AT - timedelta(days=1))
    dump_server.publish(VERSIONS, b"tod", content_length=len(b"today"))

    with pytest.raises(DownloadError, match=f"{VERSIONS}: staženo 3 z 5 bajtů"):
        download_dumps(tmp_path, [VERSIONS], dump_server.urlopen)

    assert (tmp_path / VERSIONS).read_bytes() == b"yesterday"
    assert [path.name for path in tmp_path.iterdir()] == [VERSIONS]


def test_a_dump_unchanged_since_the_previous_download_is_kept(
    dump_server: FakeDumpServer, tmp_path: Path
) -> None:
    dump_server.publish(VERSIONS, b"versions")
    download_dumps(tmp_path, [VERSIONS], dump_server.urlopen)

    summary = download_dumps(tmp_path, [VERSIONS], dump_server.urlopen)

    assert summary == DownloadSummary(downloaded=[], unchanged=[VERSIONS])
    assert (tmp_path / VERSIONS).read_bytes() == b"versions"


def test_a_dump_newer_than_the_stored_one_replaces_it(
    dump_server: FakeDumpServer, tmp_path: Path
) -> None:
    write_dump(tmp_path / VERSIONS, b"yesterday", modified=DUMP_PUBLISHED_AT - timedelta(days=1))
    dump_server.publish(VERSIONS, b"today")

    summary = download_dumps(tmp_path, [VERSIONS], dump_server.urlopen)

    assert summary.downloaded == [VERSIONS]
    assert (tmp_path / VERSIONS).read_bytes() == b"today"


def test_a_dump_the_server_does_not_have_fails_with_its_name(
    dump_server: FakeDumpServer, tmp_path: Path
) -> None:
    with pytest.raises(DownloadError, match=f"{VERSIONS}: server odpověděl 404 Not Found"):
        download_dumps(tmp_path, [VERSIONS], dump_server.urlopen)


def test_an_unreachable_server_fails_with_the_name_of_the_dump(tmp_path: Path) -> None:
    def unreachable(request: urllib.request.Request, *, timeout: float) -> FakeHttpResponse:
        raise urllib.error.URLError("Name or service not known")

    with pytest.raises(DownloadError, match=f"{VERSIONS}: .*Name or service not known"):
        download_dumps(tmp_path, [VERSIONS], unreachable)
