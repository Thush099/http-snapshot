import pytest

from http_snapshot.core import Snapshot, diff, normalize_headers, snapshot_response


class FakeResponse:
    def __init__(self, status=200, headers=None, text=""):
        self.status_code = status
        self.headers = headers or {}
        self.text = text


def test_normalize_headers_drops_volatile_and_filters():
    headers = {"Content-Type": "application/json", "Date": "now", "X-Trace": "t"}
    assert normalize_headers(headers) == {"content-type": "application/json", "x-trace": "t"}
    assert normalize_headers(headers, include=["content-type"]) == {
        "content-type": "application/json"
    }


def test_snapshot_response_normalizes_and_hashes():
    snap = snapshot_response(
        FakeResponse(201, {"Content-Type": "text/plain"}, "hello"),
        url="http://x/",
        method="post",
    )
    assert snap.status == 201 and snap.method == "POST"
    assert snap.headers == {"content-type": "text/plain"}
    assert len(snap.body_sha256) == 64


def test_diff_identical():
    a = snapshot_response(FakeResponse(200, {"X-Trace": "t"}, "same"), url="u")
    b = snapshot_response(FakeResponse(200, {"X-Trace": "t"}, "same"), url="u")
    assert diff(a, b)["identical"] is True


def test_diff_status_change():
    a = snapshot_response(FakeResponse(200, {}, "x"), url="u")
    b = snapshot_response(FakeResponse(500, {}, "x"), url="u")
    report = diff(a, b)
    assert report["identical"] is False and report["status_changed"] is True
    assert report["old_status"] == 200 and report["new_status"] == 500


def test_diff_header_changes():
    a = snapshot_response(FakeResponse(200, {"Keep": "1", "Drop": "2"}, ""), url="u")
    b = snapshot_response(FakeResponse(200, {"Keep": "1", "Add": "3"}, ""), url="u")
    kinds = {c["kind"] for c in diff(a, b)["header_changes"]}
    assert {"header_removed", "header_added"} <= kinds


def test_diff_reports_trailing_newline_only_change():
    a = snapshot_response(FakeResponse(200, {}, "line1\nline2"), url="u")
    b = snapshot_response(FakeResponse(200, {}, "line1\nline2\n"), url="u")
    report = diff(a, b)
    assert report["body_changed"] is True
    assert "trailing newline" in report["body_diff"]


def test_diff_reports_line_ending_only_change():
    a = snapshot_response(FakeResponse(200, {}, "line1\r\nline2\r\n"), url="u")
    b = snapshot_response(FakeResponse(200, {}, "line1\nline2\n"), url="u")
    report = diff(a, b)
    assert report["body_changed"] is True
    assert "line endings" in report["body_diff"]


def test_diff_body_change_includes_unified_diff():
    a = snapshot_response(FakeResponse(200, {}, "line1\nline2"), url="u")
    b = snapshot_response(FakeResponse(200, {}, "line1\nCHANGED"), url="u")
    report = diff(a, b)
    assert report["body_changed"] is True and "CHANGED" in report["body_diff"]


def test_snapshot_roundtrip_json():
    snap = snapshot_response(FakeResponse(200, {"X-Trace": "t"}, "body"), url="http://x/")
    assert Snapshot.from_json(snap.to_json()) == snap


def test_snapshot_roundtrip_preserves_include_headers():
    snap = snapshot_response(
        FakeResponse(200, {"Content-Type": "text/plain", "X-Other": "1"}, "body"),
        url="http://x/",
        include_headers=["Content-Type"],
    )
    assert snap.include_headers == ["content-type"]
    assert Snapshot.from_json(snap.to_json()) == snap


def test_snapshot_from_json_rejects_non_object():
    for text in ("[]", '"text"', "null"):
        with pytest.raises(ValueError):
            Snapshot.from_json(text)


def test_snapshot_from_json_requires_url():
    with pytest.raises(ValueError):
        Snapshot.from_json("{}")


def test_snapshot_from_json_validates_field_types():
    with pytest.raises(ValueError):
        Snapshot.from_json('{"url": "u", "headers": []}')
    with pytest.raises(ValueError):
        Snapshot.from_json('{"url": "u", "body": 123}')
    with pytest.raises(ValueError):
        Snapshot.from_json('{"url": "u", "include_headers": "content-type"}')


def test_diff_respects_snapshot_include_headers():
    # Baseline captured only content-type; live response has extra headers.
    old = snapshot_response(
        FakeResponse(200, {"Content-Type": "application/json", "X-Trace": "t"}, "same"),
        url="u",
        include_headers=["content-type"],
    )
    new = snapshot_response(
        FakeResponse(
            200, {"Content-Type": "application/json", "X-Trace": "t", "X-Extra": "e"}, "same"
        ),
        url="u",
    )
    report = diff(old, new)
    assert report["identical"] is True
    assert report["header_changes"] == []


def test_diff_include_headers_still_detects_drift():
    old = snapshot_response(
        FakeResponse(200, {"Content-Type": "application/json", "X-Ignored": "a"}, "same"),
        url="u",
        include_headers=["content-type"],
    )
    new = snapshot_response(
        FakeResponse(200, {"Content-Type": "text/plain", "X-Ignored": "b"}, "same"),
        url="u",
    )
    report = diff(old, new)
    assert report["identical"] is False
    assert report["header_changes"] == [
        {
            "kind": "header_changed",
            "name": "content-type",
            "from": "application/json",
            "to": "text/plain",
        }
    ]
