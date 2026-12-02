"""Command-line interface: capture, diff, and check HTTP responses."""
from __future__ import annotations

import argparse
import json
import sys

from .core import Snapshot, capture, diff


def _parse_headers(pairs):
    headers = {}
    for pair in pairs or []:
        if ":" not in pair:
            raise SystemExit(f"invalid --header (expected 'Name: value'): {pair!r}")
        name, value = pair.split(":", 1)
        headers[name.strip()] = value.strip()
    return headers


def _load(path) -> Snapshot:
    try:
        with open(path, encoding="utf-8") as handle:
            return Snapshot.from_json(handle.read())
    except FileNotFoundError:
        raise SystemExit(f"snapshot not found: {path}")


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
    parser = argparse.ArgumentParser(prog="http-snapshot", description="Snapshot and diff HTTP responses for API regression testing.")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="Capture a response to a snapshot file.")
    cap.add_argument("url")
    cap.add_argument("-o", "--output", required=True, help="Snapshot JSON to write.")
    cap.add_argument("-X", "--method", default="GET")
    cap.add_argument("-H", "--header", action="append", help="Request header 'Name: value' (repeatable).")
    cap.add_argument("--include-header", action="append", help="Only compare these response headers (default: all but volatile).")

    dif = sub.add_parser("diff", help="Capture a live response and diff it against a snapshot.")
    dif.add_argument("url")
    dif.add_argument("snapshot", help="Snapshot JSON to compare against.")
    dif.add_argument("-X", "--method", default="GET")
    dif.add_argument("-H", "--header", action="append")

    chk = sub.add_parser("check", help="Check every {url, snapshot} entry in a manifest; non-zero exit on drift.")
    chk.add_argument("manifest", help="JSON list of {url, snapshot, method?} entries.")

    args = parser.parse_args(argv)

    if args.command == "capture":
        snap = capture(args.url, method=args.method, headers=_parse_headers(args.header), include_headers=args.include_header)
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(snap.to_json())
        print(f"captured {args.url} -> {args.output} (status {snap.status})")
        return 0

    if args.command == "diff":
        current = capture(args.url, method=args.method, headers=_parse_headers(args.header))
        return _report(diff(_load(args.snapshot), current))

    if args.command == "check":
        try:
            with open(args.manifest, encoding="utf-8") as handle:
                entries = json.load(handle)
        except FileNotFoundError:
            raise SystemExit(f"manifest not found: {args.manifest}")
        exit_code = 0
        for entry in entries:
            current = capture(entry["url"], method=entry.get("method", "GET"))
            report = diff(_load(entry["snapshot"]), current)
            print(f"[{'OK' if report['identical'] else 'DRIFT'}] {entry['url']}")
            if not report["identical"]:
                exit_code = 1
                _report(report)
        return exit_code

    return 2


if __name__ == "__main__":
    sys.exit(main())
