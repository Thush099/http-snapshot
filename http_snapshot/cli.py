"""Command-line interface: capture, diff, and check HTTP responses."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import requests

from .core import Snapshot, capture, diff

logger = logging.getLogger("http_snapshot")


def _parse_headers(pairs):
    headers = {}
    for pair in pairs or []:
        if ":" not in pair:
            raise SystemExit(f"invalid --header (expected 'Name: value'): {pair!r}")
        name, value = pair.split(":", 1)
        headers[name.strip()] = value.strip()
    return headers


def _load(path) -> Snapshot:
    path = Path(path).expanduser()
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        raise SystemExit(f"snapshot not found: {path}") from None
    except (OSError, UnicodeError) as exc:
        raise SystemExit(f"cannot read snapshot {path}: {exc}") from None
    try:
        return Snapshot.from_json(text)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"invalid snapshot {path}: {exc}") from None


def _load_manifest(path) -> list:
    path = Path(path).expanduser()
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        raise SystemExit(f"manifest not found: {path}") from None
    except (OSError, UnicodeError) as exc:
        raise SystemExit(f"cannot read manifest {path}: {exc}") from None
    try:
        entries = json.loads(text)
    except ValueError as exc:
        raise SystemExit(f"invalid manifest {path}: {exc}") from None
    if not isinstance(entries, list):
        raise SystemExit(f"invalid manifest {path}: expected a JSON list") from None
    return entries


def _capture(url, **kwargs):
    try:
        return capture(url, **kwargs)
    except (requests.RequestException, ValueError) as exc:
        # requests raises RequestException for network/URL errors, but invalid
        # methods and non-Latin-1 header values raise ValueError from the
        # underlying HTTP stack. Report both as clean CLI errors.
        raise SystemExit(f"request failed for {url}: {exc}") from None


def _report(report: dict) -> int:
    """Print a drift report; return the process exit code (0 = identical, 1 = drift)."""
    if report["identical"]:
        print("OK: responses are identical.")
        return 0
    print("DRIFT detected:")
    if report["status_changed"]:
        print(f"  - status_changed: {report.get('old_status')!r} -> {report.get('new_status')!r}")
    for change in report["header_changes"]:
        kind = change["kind"]
        name = change["name"]
        if kind == "header_changed":
            print(f"  - {kind}: {name} ({change['from']!r} -> {change['to']!r})")
        else:
            print(f"  - {kind}: {name} ({change.get('value')!r})")
    if report["body_changed"]:
        print("  - body changed:")
        for line in report["body_diff"].splitlines():
            print(f"      {line}")
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="http-snapshot",
        description="Snapshot and diff HTTP responses for API regression testing.",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging to stderr.")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="Capture a response to a snapshot file.")
    cap.add_argument("url")
    cap.add_argument("-o", "--output", required=True, help="Snapshot JSON to write.")
    cap.add_argument("-X", "--method", default="GET")
    cap.add_argument(
        "-H", "--header", action="append", help="Request header 'Name: value' (repeatable)."
    )
    cap.add_argument(
        "--include-header",
        action="append",
        help="Only compare these response headers (default: all but volatile).",
    )

    dif = sub.add_parser("diff", help="Capture a live response and diff it against a snapshot.")
    dif.add_argument("url")
    dif.add_argument("snapshot", help="Snapshot JSON to compare against.")
    dif.add_argument(
        "-X", "--method", default=None, help="HTTP method (default: method stored in the snapshot)."
    )
    dif.add_argument("-H", "--header", action="append")

    chk = sub.add_parser(
        "check", help="Check every {url, snapshot} entry in a manifest; non-zero exit on drift."
    )
    chk.add_argument("manifest", help="JSON list of {url, snapshot, method?} entries.")

    args = parser.parse_args(argv)
    log_level = "DEBUG" if args.verbose else os.environ.get("LOG_LEVEL", "WARNING")
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.WARNING),
        format="%(levelname)s %(name)s: %(message)s",
    )
    logger.debug("Running command=%s", args.command)

    if args.command == "capture":
        snap = _capture(
            args.url,
            method=args.method,
            headers=_parse_headers(args.header),
            include_headers=args.include_header,
        )
        output = Path(args.output).expanduser()
        try:
            with open(output, "w", encoding="utf-8") as handle:
                handle.write(snap.to_json())
        except OSError as exc:
            raise SystemExit(f"cannot write snapshot {output}: {exc}") from None
        print(f"captured {args.url} -> {output} (status {snap.status})")
        return 0

    if args.command == "diff":
        baseline = _load(args.snapshot)
        method = args.method if args.method is not None else baseline.method
        current = _capture(args.url, method=method, headers=_parse_headers(args.header))
        return _report(diff(baseline, current))

    if args.command == "check":
        manifest = Path(args.manifest).expanduser()
        entries = _load_manifest(manifest)
        manifest_dir = manifest.resolve().parent
        exit_code = 0
        for index, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                raise SystemExit(f"manifest entry {index} must be a JSON object") from None
            url = entry.get("url")
            snapshot = entry.get("snapshot")
            method = entry.get("method")
            if not isinstance(url, str) or not url:
                raise SystemExit(f"manifest entry {index} needs a non-empty 'url'") from None
            if not isinstance(snapshot, str) or not snapshot:
                raise SystemExit(f"manifest entry {index} needs a non-empty 'snapshot'") from None
            if method is not None and (not isinstance(method, str) or not method):
                raise SystemExit(f"manifest entry {index} has an invalid 'method'") from None
            snapshot_path = Path(snapshot).expanduser()
            if not snapshot_path.is_absolute():
                snapshot_path = manifest_dir / snapshot_path
            baseline = _load(snapshot_path)
            current = _capture(url, method=method or baseline.method)
            report = diff(baseline, current)
            print(f"[{'OK' if report['identical'] else 'DRIFT'}] {url}")
            if not report["identical"]:
                exit_code = 1
                _report(report)
        return exit_code

    return 2


if __name__ == "__main__":
    sys.exit(main())
