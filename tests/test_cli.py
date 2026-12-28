import json
import subprocess
from pathlib import Path

import pytest

from http_snapshot.cli import main


def test_capture_then_diff_is_identical(local_server, tmp_path, capsys):
    snap_file = tmp_path / "s.json"
    assert main(["capture", local_server + "/ping", "-o", str(snap_file)]) == 0
    assert main(["diff", local_server + "/ping", str(snap_file)]) == 0
    assert "identical" in capsys.readouterr().out


def test_diff_detects_drift(local_server, tmp_path, capsys):
    snap_file = tmp_path / "s.json"
    good = {
        "url": local_server + "/ping",
        "method": "GET",
        "status": 999,
        "headers": {},
        "body": "different",
        "body_sha256": "",
        "captured_at": "",
    }
    snap_file.write_text(json.dumps(good))
    assert main(["diff", local_server + "/ping", str(snap_file)]) == 1
    out = capsys.readouterr().out
    assert "DRIFT" in out
    assert "status_changed: 999 -> 200" in out


def test_check_manifest_all_ok(local_server, tmp_path, capsys):
    snap_file = tmp_path / "s.json"
    main(["capture", local_server + "/ping", "-o", str(snap_file)])
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"url": local_server + "/ping", "snapshot": str(snap_file)}]))
    assert main(["check", str(manifest)]) == 0
    assert "OK" in capsys.readouterr().out


def test_cli_expands_tilde_paths(local_server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    snap_file = tmp_path / "s.json"
    assert main(["capture", local_server + "/ping", "-o", "~/s.json"]) == 0
    assert snap_file.is_file()
    capsys.readouterr()
    assert main(["diff", local_server + "/ping", "~/s.json"]) == 0
    assert "identical" in capsys.readouterr().out

    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"url": local_server + "/ping", "snapshot": "s.json"}]))
    assert main(["check", "~/m.json"]) == 0
    assert "OK" in capsys.readouterr().out


def test_diff_rejects_malformed_snapshot(tmp_path):
    snap_file = tmp_path / "bad.json"
    snap_file.write_text("{not json")
    with pytest.raises(SystemExit) as exc:
        main(["diff", "http://127.0.0.1:1/ping", str(snap_file)])
    assert "invalid snapshot" in str(exc.value)


def test_diff_rejects_non_object_snapshot(tmp_path):
    snap_file = tmp_path / "bad.json"
    snap_file.write_text("[]")
    with pytest.raises(SystemExit) as exc:
        main(["diff", "http://127.0.0.1:1/ping", str(snap_file)])
    assert "must be a JSON object" in str(exc.value)


def test_check_rejects_malformed_manifest(tmp_path):
    manifest = tmp_path / "bad.json"
    manifest.write_text("{not json")
    with pytest.raises(SystemExit) as exc:
        main(["check", str(manifest)])
    assert "invalid manifest" in str(exc.value)


def test_check_rejects_incomplete_entry(tmp_path):
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"url": "http://127.0.0.1:1/ping"}]))
    with pytest.raises(SystemExit) as exc:
        main(["check", str(manifest)])
    assert "snapshot" in str(exc.value)


def test_check_resolves_relative_snapshot_from_manifest(local_server, tmp_path, capsys):
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    snap_file = snap_dir / "s.json"
    assert main(["capture", local_server + "/ping", "-o", str(snap_file)]) == 0
    capsys.readouterr()
    manifest = tmp_path / "m.json"
    manifest.write_text(
        json.dumps([{"url": local_server + "/ping", "snapshot": "snapshots/s.json"}])
    )
    assert main(["check", str(manifest)]) == 0
    assert "OK" in capsys.readouterr().out


def test_diff_uses_baseline_method(local_server, tmp_path, capsys):
    snap_file = tmp_path / "post.json"
    assert main(["capture", local_server + "/ping", "-o", str(snap_file), "-X", "POST"]) == 0
    capsys.readouterr()
    assert main(["diff", local_server + "/ping", str(snap_file)]) == 0
    assert "identical" in capsys.readouterr().out


def test_check_uses_snapshot_method_when_manifest_omits_it(local_server, tmp_path, capsys):
    snap_file = tmp_path / "post.json"
    assert main(["capture", local_server + "/ping", "-o", str(snap_file), "-X", "POST"]) == 0
    capsys.readouterr()
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"url": local_server + "/ping", "snapshot": str(snap_file)}]))
    assert main(["check", str(manifest)]) == 0
    assert "OK" in capsys.readouterr().out


def test_capture_reports_invalid_url_without_traceback(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["capture", "not-a-url", "-o", str(tmp_path / "s.json")])
    assert "request failed" in str(exc.value)


@pytest.mark.parametrize(
    "option",
    [
        ["-X", "GET POST"],
        ["-H", "X-Note: 😀"],
    ],
)
def test_capture_reports_invalid_request_options_without_traceback(tmp_path, option):
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "capture",
                "http://127.0.0.1:1/ping",
                "-o",
                str(tmp_path / "s.json"),
                *option,
            ]
        )
    assert "request failed" in str(exc.value)


def test_capture_include_header_filters_diff(local_server, tmp_path, capsys):
    snap_file = tmp_path / "s.json"
    assert (
        main(
            [
                "capture",
                local_server + "/ping",
                "-o",
                str(snap_file),
                "--include-header",
                "content-type",
            ]
        )
        == 0
    )
    capsys.readouterr()  # clear capture output
    assert main(["diff", local_server + "/ping", str(snap_file)]) == 0
    assert "identical" in capsys.readouterr().out


def test_documented_snapshot_files_can_be_committed():
    """Baselines must be committable or the documented CI check cannot work."""
    repo = Path(__file__).resolve().parents[1]
    if not (repo / ".git").exists():
        pytest.skip("not a git checkout")
    result = subprocess.run(
        ["git", "check-ignore", "user.snapshot.json"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, f"snapshot files are ignored: {result.stdout}"


def test_parse_headers_and_missing_files_errors(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "capture",
                "http://127.0.0.1:1/ping",
                "-o",
                str(tmp_path / "s.json"),
                "-H",
                "badheader",
            ]
        )
    assert "invalid --header" in str(exc.value)

    with pytest.raises(SystemExit) as exc:
        main(["diff", "http://127.0.0.1:1/ping", str(tmp_path / "missing.json")])
    assert "snapshot not found" in str(exc.value)

    with pytest.raises(SystemExit) as exc:
        main(["check", str(tmp_path / "missing-manifest.json")])
    assert "manifest not found" in str(exc.value)

    bad_manifest = tmp_path / "not-list.json"
    bad_manifest.write_text('{"url": "http://127.0.0.1:1/ping"}')
    with pytest.raises(SystemExit) as exc:
        main(["check", str(bad_manifest)])
    assert "expected a JSON list" in str(exc.value)


def test_check_manifest_reports_drift(local_server, tmp_path, capsys):
    snap_file = tmp_path / "s.json"
    snap_file.write_text(
        json.dumps(
            {
                "url": local_server + "/ping",
                "method": "GET",
                "status": 500,
                "headers": {},
                "body": "old",
                "body_sha256": "",
                "captured_at": "",
            }
        )
    )
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"url": local_server + "/ping", "snapshot": str(snap_file)}]))
    assert main(["check", str(manifest)]) == 1
    out = capsys.readouterr().out
    assert "DRIFT" in out
    assert "status_changed" in out


def test_report_formats_header_and_body_changes(capsys):
    from http_snapshot.cli import _report

    rc = _report(
        {
            "identical": False,
            "status_changed": False,
            "header_changes": [
                {"kind": "header_changed", "name": "x-test", "from": "a", "to": "b"},
                {"kind": "header_added", "name": "x-new", "value": "c"},
            ],
            "body_changed": True,
            "body_diff": "-old\n+new",
        }
    )
    assert rc == 1
    out = capsys.readouterr().out
    assert "header_changed: x-test" in out
    assert "header_added: x-new" in out
    assert "+new" in out
