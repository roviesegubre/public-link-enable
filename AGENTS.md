# AGENTS.md

Guidelines for automated coding agents working in this repository.

## Setup & Commands

- Install dependencies: `uv sync`
- Lint: `uv run ruff check .`
- Format check: `uv run ruff format --check .`
- Tests: `uv run pytest`

## Workflow

- Never push directly to `main`. Always branch (`feat/<slug>` or `fix/<slug>`) and open a Pull Request.
- Never commit secrets, `.env` files, keys, or virtual environments.
