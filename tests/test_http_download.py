import email.utils
import urllib.request
from pathlib import Path

import pytest

from conftest import DUMP_PUBLISHED_AT, FakeCellar, FakeHttpResponse
from http_download import DownloadError, PacedOpener, save_response

TARGET = "package.zip"


def response(payload: bytes, headers: dict[str, str] | None = None) -> FakeHttpResponse:
    return FakeHttpResponse(payload, headers or {"Content-Length": str(len(payload))})


def test_saved_response_replaces_the_previous_file(tmp_path: Path) -> None:
    target = tmp_path / TARGET
    target.write_bytes(b"old")

    save_response(response(b"new"), target)

    assert target.read_bytes() == b"new"
    assert [path.name for path in tmp_path.iterdir()] == [TARGET]


def test_incomplete_response_fails_and_keeps_the_previous_file(tmp_path: Path) -> None:
    target = tmp_path / TARGET
    target.write_bytes(b"old")

    with pytest.raises(DownloadError, match=f"{TARGET}: staženo 3 z 5 bajtů"):
        save_response(response(b"new", {"Content-Length": "5"}), target)

    assert target.read_bytes() == b"old"
    assert [path.name for path in tmp_path.iterdir()] == [TARGET]


def test_saved_file_carries_the_last_modification_time_from_the_server(tmp_path: Path) -> None:
    target = tmp_path / TARGET
    last_modified = email.utils.format_datetime(DUMP_PUBLISHED_AT, usegmt=True)

    save_response(response(b"new", {"Last-Modified": last_modified}), target)

    assert target.stat().st_mtime == DUMP_PUBLISHED_AT.timestamp()


def test_response_over_the_size_limit_fails_without_leaving_a_file(tmp_path: Path) -> None:
    target = tmp_path / TARGET
    unannounced = response(b"0123456789", headers={"Content-Type": "application/zip"})

    with pytest.raises(DownloadError, match=f"{TARGET}: víc než 8 bajtů"):
        save_response(unannounced, target, max_bytes=8)

    assert list(tmp_path.iterdir()) == []


def test_paced_opener_pauses_between_requests_but_not_before_the_first(
    cellar: FakeCellar,
) -> None:
    cellar.publish("A", b"a")
    cellar.publish("B", b"b")
    pauses: list[float] = []
    opener = PacedOpener(cellar.urlopen, pause_seconds=1.5, sleep=pauses.append)

    opener(urllib.request.Request("https://cellar/A"), timeout=1)
    assert pauses == []
    opener(urllib.request.Request("https://cellar/B"), timeout=1)

    assert pauses == [1.5]
    assert cellar.requested == ["A", "B"]
