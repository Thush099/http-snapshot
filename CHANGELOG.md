# Changelog

## [0.1.3] - 2026-12-27

### Added
- Committed `uv.lock` for reproducible installs, Ruff/Mypy configuration, enforced `pytest-cov` (`>=80%`), and `pip-audit` security scanning in CI.
- Structured `logging.getLogger("http_snapshot")` logging with `--verbose` and `LOG_LEVEL` support.
- `CONTRIBUTING.md`, `SECURITY.md`, and Dependabot configuration.

### Changed
- Raised `requests` floor to `>=2.32.4` for patched security releases.
