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

```bash
pip install http-snapshot
# or from source
pip install -e ".[dev]"
```

## Usage

### 1. Capture a baseline

```bash
http-snapshot capture https://api.example.com/users/1 -o user.snapshot.json
```

This stores the status, the meaningful response headers (volatile ones like `Date` and
`Set-Cookie` are ignored by default), the body, and a body SHA-256.

### 2. Diff against the baseline

```bash
http-snapshot diff https://api.example.com/users/1 user.snapshot.json
```

Exit code `0` when identical, `1` when anything drifted. The report spells out exactly
what changed:

```
DRIFT detected:
  - header_changed: content-type ('application/json' -> 'text/html')
  - body changed:
      --- captured
      +++ current
      - {"name": "Ada"}
      + {"name": "Ada", "active": true}
```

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

### Request headers and methods

```bash
http-snapshot capture https://api.example.com/me -o me.json \
  -X GET -H "Authorization: Bearer $TOKEN"
```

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
- **Body** changes, reported with a unified diff.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

The test suite runs against a local in-process HTTP server — no network required.

## License

MIT.
