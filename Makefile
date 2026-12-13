.PHONY: setup lint typecheck test check web-setup web-build web-check check-all

setup:
	uv sync

lint:
	uv run ruff check .

typecheck:
	uv run mypy

test:
	uv run pytest

check: lint typecheck test

web-setup:
	npm --prefix web install

web-build:
	npm --prefix web run build

web-check:
	npm --prefix web run typecheck

check-all: check web-check
