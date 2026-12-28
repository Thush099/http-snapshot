# Contributing

```bash
uv sync --extra dev
uv run ruff check .
uv run mypy http_snapshot
uv run pytest --cov=http_snapshot --cov-report=term-missing --cov-fail-under=80
```
