"""Capture and diff HTTP responses for API regression testing.

Built for the `requests` community: snapshot an endpoint's response, then diff a later
response against it to catch accidental behaviour changes during refactors, migrations,
or dependency upgrades. The comparison logic is pure (no network) so it is easy to test.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from difflib import unified_diff

logger = logging.getLogger("http_snapshot")

# Headers that legitimately change on every request and must not count as drift.
VOLATILE_HEADERS = {
    "date",
    "set-cookie",
    "etag",
    "last-modified",
    "expires",
    "age",
    "cf-ray",
    "x-request-id",
    "x-correlation-id",
    "x-amzn-requestid",
    "transfer-encoding",
    "connection",
    "keep-alive",
}


@dataclass
class Snapshot:
    url: str
    method: str = "GET"
    status: int = 0
    headers: dict = field(default_factory=dict)
    body: str = ""
    body_sha256: str = ""
    captured_at: str = ""
    # When set, only these response headers (lower-cased) were captured/compared.
    include_headers: list | None = None
    # The response bytes exactly as received, base64-encoded, when they are not the
    # UTF-8 encoding of `body`. A snapshot is UTF-8 JSON, so bodies that are not
    # UTF-8 (or not text at all) need this or they cannot round-trip unchanged.
    content: str | None = None
    content_sha256: str = ""
    # Set instead of `content` for a response object that only exposes decoded
    # text (`requests.Response.text`); it travels unencoded in the file.
    _text_only: bytes | None = field(default=None, repr=False, compare=False)

    @property
    def text(self) -> str:
        """Body decoded as UTF-8, with invalid bytes replaced — safe to print."""
        return (self.content_bytes or b"").decode("utf-8", "replace")

    @property
    def content_bytes(self) -> bytes | None:
        """The original body bytes, or None for a snapshot that only holds text."""
        if self._text_only is not None:
            return self._text_only
        if not self.content:
            # `body` is UTF-8 and lossless whenever `content` was not needed.
            return self.body.encode("utf-8")
        return base64.b64decode(self.content)

    def __post_init__(self) -> None:
        if not isinstance(self.url, str) or not self.url:
            raise ValueError("snapshot url must be a non-empty string")
        if not isinstance(self.method, str) or not self.method:
            raise ValueError("snapshot method must be a non-empty string")
        if not isinstance(self.status, int) or isinstance(self.status, bool):
            raise ValueError("snapshot status must be an integer")
        if not isinstance(self.headers, dict):
            raise ValueError("snapshot headers must be a JSON object")
        if not all(
            isinstance(name, str) and isinstance(value, str) for name, value in self.headers.items()
        ):
            raise ValueError("snapshot header names and values must be strings")
        if not isinstance(self.body, str):
            raise ValueError("snapshot body must be a string")
        if not isinstance(self.body_sha256, str):
            raise ValueError("snapshot body_sha256 must be a string")
        if not isinstance(self.captured_at, str):
            raise ValueError("snapshot captured_at must be a string")
        if self.include_headers is not None and (
            not isinstance(self.include_headers, list)
            or not all(isinstance(name, str) for name in self.include_headers)
        ):
            raise ValueError("snapshot include_headers must be a list of strings or null")
        if self.content is not None:
            if not isinstance(self.content, str):
                raise ValueError("snapshot content must be a base64 string or null")
            try:
                base64.b64decode(self.content, validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("snapshot content must be valid base64") from None
        if not isinstance(self.content_sha256, str):
            raise ValueError("snapshot content_sha256 must be a string")

    def to_json(self) -> str:
        # `content` is already the base64 string; only the decoded-response
        # marker is in-memory state that must not reach the file.
        data = asdict(self)
        data["_text_only"] = None
        return json.dumps(data, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Snapshot:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("snapshot must be a JSON object")
        if "url" not in data:
            raise ValueError("snapshot must include a url")
        return cls(
            **{k: data[k] for k in cls.__dataclass_fields__ if not k.startswith("_") and k in data}
        )


def normalize_headers(headers, *, exclude=VOLATILE_HEADERS, include=None) -> dict:
    """Lower-cased header map with volatile and (optionally) unwanted headers dropped."""
    allowed = {h.lower() for h in include} if include else None
    out = {}
    for key, value in (headers or {}).items():
        low = key.lower()
        if low in exclude:
            continue
        if allowed is not None and low not in allowed:
            continue
        out[low] = value
    return out


def snapshot_response(response, *, url, method="GET", include_headers=None) -> Snapshot:
    """Build a Snapshot from a `requests` response-like object (duck-typed for tests)."""
    raw = getattr(response, "content", None)
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw)
        body = raw.decode("utf-8", "replace")
        # Plain text travels as itself so snapshots stay readable and diffable;
        # anything else has to be preserved as bytes or the baseline is lossy.
        encoded, text_only = (
            (None, None)
            if body.encode("utf-8") == raw
            else (base64.b64encode(raw).decode("ascii"), None)
        )
    else:
        # No raw bytes to preserve: this is already decoded text.
        body = response.text
        raw = body.encode("utf-8")
        encoded, text_only = None, raw
    allowed = sorted({h.lower() for h in include_headers}) if include_headers else None
    return Snapshot(
        url=url,
        method=method.upper(),
        status=response.status_code,
        headers=normalize_headers(response.headers, include=include_headers),
        body=body,
        body_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        captured_at=datetime.now(timezone.utc).isoformat(),
        include_headers=allowed,
        content=encoded,
        content_sha256=hashlib.sha256(raw).hexdigest(),
        _text_only=text_only,
    )


def capture(
    url, *, method="GET", headers=None, data=None, timeout=10, session=None, include_headers=None
) -> Snapshot:
    """Perform a request and return a Snapshot. `session` is injectable for tests."""
    sess = session
    if sess is None:
        import requests

        sess = requests
    response = sess.request(method, url, headers=headers, data=data, timeout=timeout)
    logger.debug(
        "Captured %s %s -> HTTP %s", method.upper(), url, getattr(response, "status_code", "?")
    )
    return snapshot_response(response, url=url, method=method, include_headers=include_headers)


def diff(old: Snapshot, new: Snapshot, *, context_lines: int = 3) -> dict:
    """Compare two snapshots and report drift. Pure — no network.

    Returns a report with `identical`, per-header changes, and a unified body diff.
    If the baseline snapshot was captured with `include_headers`, only those
    headers are compared so that filtered captures do not report spurious drift.
    """
    changes = []
    old_h, new_h = dict(old.headers or {}), dict(new.headers or {})
    allowed = {h.lower() for h in old.include_headers} if old.include_headers else None
    if allowed is not None:
        old_h = {k: v for k, v in old_h.items() if k in allowed}
        new_h = {k: v for k, v in new_h.items() if k in allowed}
    for name in sorted(set(old_h) | set(new_h)):
        if name not in new_h:
            changes.append({"kind": "header_removed", "name": name, "value": old_h[name]})
        elif name not in old_h:
            changes.append({"kind": "header_added", "name": name, "value": new_h[name]})
        elif old_h[name] != new_h[name]:
            changes.append(
                {"kind": "header_changed", "name": name, "from": old_h[name], "to": new_h[name]}
            )

    # Compare the bytes when both snapshots have them: two different bodies can
    # share one lossy `text` (every non-UTF-8 byte decodes to U+FFFD).
    old_bytes, new_bytes = old.content_bytes, new.content_bytes
    if old_bytes is not None and new_bytes is not None:
        body_changed = old_bytes != new_bytes
        old_text = old_bytes.decode("utf-8", "replace")
        new_text = new_bytes.decode("utf-8", "replace")
    else:
        body_changed = old.body != new.body
        old_text = old.body or ""
        new_text = new.body or ""
    body_diff = ""
    if body_changed:
        body_diff = "\n".join(
            unified_diff(
                old_text.splitlines(),
                new_text.splitlines(),
                fromfile="captured",
                tofile="current",
                lineterm="",
                n=context_lines,
            )
        )
        if not body_diff:
            # splitlines() hides final-newline and line-ending differences, so
            # the unified diff can be empty even though the bodies differ.
            body_diff = "body differs only in line endings or a trailing newline"
        if (
            old_bytes is not None
            and new_bytes is not None
            and (old_text.encode("utf-8") != old_bytes or new_text.encode("utf-8") != new_bytes)
        ):
            # The text above came from a lossy decode, so say so: bytes that are
            # not UTF-8 cannot be shown faithfully.
            note = "body is not UTF-8 text; compare body_sha256/content_sha256 for the exact bytes"
            body_diff = f"{body_diff}\n{note}" if body_diff else note

    return {
        "identical": not changes and not body_changed and old.status == new.status,
        "status_changed": old.status != new.status,
        "old_status": old.status,
        "new_status": new.status,
        "header_changes": changes,
        "body_changed": body_changed,
        "body_diff": body_diff,
    }
