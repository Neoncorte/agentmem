# Contributing

Thanks for looking. **agentmem** is licensed under Apache-2.0; a pull request or patch is a contribution under the same terms.

The public surface is small (`create_knowledge_base`, `KnowledgeBase`). Prefer fixing or extending that path over adding parallel APIs.

## Setup

Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker (for integration tests). Details: [docs/development/setup.md](docs/development/setup.md).

```bash
uv sync --dev
uv run ruff check src tests
uv run ruff format src tests
```

## Tests

Default pytest is **replay-only**: no live LLM or embedding calls. Full policy: [docs/development/testing.md](docs/development/testing.md).

```bash
uv run pytest -m "not integration"   # unit + replay (no Neo4j)
uv run pytest -m integration         # Neo4j via testcontainers
uv run pytest                        # full suite (what CI runs)
```

Do **not** record fixtures (`record-fixtures`, `AGENTMEM_FIXTURE_MODE=record*`) unless a prompt, model, or embedder change requires it. If you do, review the fixture diff in the PR and never commit API keys.

Prompt text changes must bump the matching `prompt_version` (`src/agentmem/config.py` / prompt modules).

## Pull requests

- Comments, docstrings, and commit messages in English.
- `uv run ruff check src tests` and `uv run ruff format --check src tests` must pass.
- Include tests for behavior changes.
- Keep every graph read/write scoped by `tenant_id`.
- Search stays LLM-free on the read path.

Architecture and extension notes: [docs/README.md](docs/README.md).
