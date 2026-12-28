"""A body must survive the trip through a snapshot file unchanged.

A snapshot is UTF-8 JSON, but response bytes are not always UTF-8 and not always
valid UTF-8 at all. Whatever the server sent must come back byte-identical when the
snapshot is read again, otherwise the baseline is corrupted and the diff starts
reporting drift that never happened.
"""

import base64
import json

import pytest

from http_snapshot.core import Snapshot, capture, diff, snapshot_response


class FakeResponse:
    def __init__(self, content, headers=None, status=200):
        self.content = content
        self.status_code = status
        self.headers = headers if headers is not None else {"content-type": "application/json"}

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")


def _roundtrip(snap):
    return Snapshot.from_json(snap.to_json())


@pytest.mark.parametrize(
    "raw, headers",
    [
        (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00", {"content-type": "image/jpeg"}),  # not UTF-8 text
        (b"PK\x03\x04\x14\x00\x00\x00", {"content-type": "application/zip"}),
        (b'{"name": "caf\xe9"}', {"content-type": "application/json"}),  # latin-1, unlabelled
        (b"\x00\x01\x02\x00", {"content-type": "application/octet-stream"}),
        (b'{"name": "Ada"}', {"content-type": "application/json"}),
        ("naïve café".encode(), {"content-type": "text/plain; charset=utf-8"}),
    ],
)
def test_body_roundtrips_byte_identical(raw, headers):
    snap = _roundtrip(snapshot_response(FakeResponse(raw, headers), url="http://x/"))
    assert snap.content_bytes == raw


def test_snapshot_without_content_still_loads():
    # Snapshots written by 0.1.1 have no `content`; they must stay readable.
    text = json.dumps(
        {
            "url": "http://x/",
            "method": "GET",
            "status": 200,
            "headers": {},
            "body": '{"ok": true}',
            "body_sha256": "",
            "captured_at": "",
        }
    )
    snap = Snapshot.from_json(text)
    assert snap.content is None
    assert snap.text == '{"ok": true}'
    assert snap.content_bytes == b'{"ok": true}'


def test_binary_baseline_does_not_drift_against_identical_response():
    raw = b"\xff\xd8\xff\xe0binary\x00payload"
    headers = {"Content-Type": "image/jpeg"}
    baseline = _roundtrip(snapshot_response(FakeResponse(raw, headers), url="http://x/"))
    current = snapshot_response(FakeResponse(raw, headers), url="http://x/")
    report = diff(baseline, current)
    assert report["identical"], report


def test_binary_change_is_reported():
    headers = {"Content-Type": "image/jpeg"}
    baseline = _roundtrip(snapshot_response(FakeResponse(b"\xffA", headers), url="http://x/"))
    current = snapshot_response(FakeResponse(b"\xffB", headers), url="http://x/")
    report = diff(baseline, current)
    assert report["body_changed"]
    assert "not UTF-8 text" in report["body_diff"]
    assert report["body_diff"].startswith("--- captured")


@pytest.mark.parametrize(
    "old_body, new_body",
    [
        (b'{"name": "Ada"}', b"\xff\xfe"),
        (b"\xff\xfe", b'{"name": "Ada"}'),
    ],
)
def test_one_sided_non_utf8_drift_is_reported(old_body, new_body):
    headers = {"Content-Type": "application/json"}
    baseline = _roundtrip(snapshot_response(FakeResponse(old_body, headers), url="http://x/"))
    current = snapshot_response(FakeResponse(new_body, headers), url="http://x/")
    report = diff(baseline, current)
    assert report["body_changed"]
    assert "body is not UTF-8 text" in report["body_diff"]
    assert report["body_diff"].startswith("--- captured")


def test_utf8_body_change_is_not_reported_as_binary():
    headers = {"Content-Type": "application/json"}
    baseline = _roundtrip(
        snapshot_response(FakeResponse(b'{"name": "Ada"}', headers), url="http://x/")
    )
    current = snapshot_response(
        FakeResponse(b'{"name": "Ada", "active": true}', headers), url="http://x/"
    )
    report = diff(baseline, current)
    assert report["body_changed"]
    assert "body is not UTF-8 text" not in report["body_diff"]
    assert report["body_diff"].startswith("--- captured\n+++ current")
    assert '-{"name": "Ada"}' in report["body_diff"]
    assert '+{"name": "Ada", "active": true}' in report["body_diff"]


def test_snapshot_file_is_valid_utf8_json_and_hides_bytes():
    snap = snapshot_response(
        FakeResponse(b"\xff\xfe\x00bad", {"content-type": "application/pdf"}), url="u"
    )
    text = snap.to_json()
    text.encode("utf-8")  # must not raise
    data = json.loads(text)
    assert base64.b64decode(data["content"]) == b"\xff\xfe\x00bad"
    assert data["content_sha256"] == snap.content_sha256


def test_capture_uses_raw_bytes(local_server):
    snap = capture(local_server + "/binary")
    assert snap.content_bytes == b"\xff\xd8binary-bytes\x00"
