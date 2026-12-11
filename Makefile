.PHONY: setup lint typecheck test check

setup:
	uv sync

lint:
	uv run ruff check .

typecheck:
	uv run mypy

test:
	uv run pytest

check: lint typecheck test
