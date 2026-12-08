# http-snapshot

**Snapshot and diff HTTP responses for API regression testing.** Capture what an
endpoint returns today, then compare it later to catch accidental behaviour changes
during refactors, dependency upgrades, or migrations.

Built for the [`requests`](https://github.com/psf/requests) community: a tiny, focused
tool that answers one question — *does this endpoint still return what it used to?* —
without locking you into a test framework or a record/replay proxy.

## Why

Refactoring an API client, upgrading a dependency, or switching backends can subtly
change responses: a header disappears, a field is renamed, a status code shifts. Unit
tests rarely catch this because they assert on your code, not the wire. `http-snapshot`
compares the actual HTTP responses, so drift shows up before your users see it.

## Install

> **Not on PyPI.** The `http-snapshot` name on PyPI belongs to an unrelated
> third-party pytest plugin that ships the same `http_snapshot` import package —
> `pip install http-snapshot` installs the wrong tool and can shadow this one.
> Install from this repository instead:

```bash
pip install "http-snapshot @ git+https://github.com/Thush099/http-snapshot.git"
```

Or work from a clone (this is also the development setup):

```bash
git clone https://github.com/Thush099/http-snapshot.git
cd http-snapshot
pip install -e ".[dev]"
```

## Usage

### 1. Capture a baseline

```bash
http-snapshot capture https://api.example.com/users/1 -o user.snapshot.json
```

This stores the status, the meaningful response headers (volatile ones like `Date` and
`Set-Cookie` are ignored by default), the body, and a body SHA-256.

Snapshots are UTF-8 JSON, so the body is stored as text when the response is valid
UTF-8. A body that is not — an image, a gzip stream, or JSON in a legacy charset — is
kept byte-for-byte as base64 in `content` (with `content_sha256`), so checks compare
the real bytes rather than a lossy decode.

### 2. Diff against the baseline

```bash
http-snapshot diff https://api.example.com/users/1 user.snapshot.json
```

Exit code `0` when identical, `1` when anything drifted. The report spells out exactly
what changed (real output from the example above after the body and type changed):

```
DRIFT detected:
  - header_changed: content-length ('15' -> '31')
  - header_changed: content-type ('application/json' -> 'text/html')
  - body changed:
      --- captured
      +++ current
      @@ -1 +1 @@
      -{"name": "Ada"}
      +{"name": "Ada", "active": true}
```

Volatile headers (`date`, `etag`, …) are dropped before comparison, but
`content-length` is kept — a changed body length is real drift.

### 3. Check many endpoints in CI

```bash
http-snapshot check manifest.json
```

`manifest.json` is a list of endpoints to guard:

```json
[
  { "url": "https://api.example.com/health", "snapshot": "health.snapshot.json" },
  { "url": "https://api.example.com/users/1", "snapshot": "user.snapshot.json", "method": "GET" }
]
```

Any drift makes the command exit non-zero — drop it straight into a CI step.
Commit the manifest and its snapshot files: CI needs the baselines in the checkout.
Relative `snapshot` paths are resolved from the manifest's directory, so
`http-snapshot check path/to/manifest.json` works from any working directory.

```
[DRIFT] https://api.example.com/health
DRIFT detected:
  - body changed:
      --- captured
      +++ current
      ...
```

### Request headers and methods

```bash
http-snapshot capture https://api.example.com/me -o me.json \
  -X GET -H "Authorization: Bearer $TOKEN"
```

Snapshots record the request method. `diff` and `check` reuse the method from the
baseline snapshot, so a POST baseline is checked with POST; pass `-X` (or a manifest
`method`) only to override it.

### Only compare the headers you care about

```bash
http-snapshot capture https://api.example.com/me -o me.json \
  --include-header content-type --include-header cache-control
```

## Python API

The comparison logic is pure and dependency-light, so you can use it directly:

```python
from http_snapshot.core import capture, diff

baseline = capture("https://api.example.com/users/1")
current = capture("https://api.example.com/users/1")
report = diff(baseline, current)

if not report["identical"]:
    print(report["body_diff"])
```

`capture()` takes an injectable `session`, so tests can pass a fake and never touch the
network.

## What counts as drift

- **Status code** changes.
- **Headers** added, removed, or changed — after dropping volatile ones (`Date`,
  `Set-Cookie`, `ETag`, `X-Request-Id`, etc.).
- **Body** changes, reported with a unified diff; a change that only affects line
  endings or the final newline is called out explicitly instead of showing an empty diff.
  Bodies that are not UTF-8 text are compared as bytes, and the diff says so.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

The test suite runs against a local in-process HTTP server — no network required.

## License

MIT.
