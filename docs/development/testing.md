# Testing

> Record/replay for LLM and embeddings; real Neo4j for integration. No live model calls on CI.

## Summary

Two pytest layers: **unit** (pure logic and `@pytest.mark.replay`) and **integration** (`@pytest.mark.integration` + Neo4j via testcontainers). Record/replay is a **mechanism**, not a third layer. External models are never hand-mocked; one local live inference is stored, then CI only replays.

## Design decisions

- **CI is replay-only.** `.github/workflows/test.yml` sets `AGENTMEM_FIXTURE_MODE=replay` and `CI=true`. `tests/conftest.py` rejects `record` / `record-missing` when `CI=true`.
- **Fingerprint is request content**, not test name. Prompt, model, schema, or input change → miss → fail until local re-record.
- **Real documents** in `tests/fixtures/documents/` for integration ingest/search — not toy strings (those belong in pure unit tests).
- **No separate golden layer.** Semantic expected YAML lives in `tests/fixtures/expected/` and is asserted from integration tests.

## How it works

```
         ┌─────────────────────────────────────────┐
         │  Integration (Neo4j + replay clients)   │
         └──────────────────┬──────────────────────┘
    ┌──────────────────────┴──────────────────────┐
    │  Unit: pure logic                             │
    │  Unit: pipeline + record/replay fixtures      │
    └───────────────────────────────────────────────┘
```

| Layer | Marker | Neo4j | LLM / embeddings | CI |
|-------|--------|-------|------------------|----|
| Unit (pure) | *(none)* | no | no | yes |
| Unit (replay) | `@pytest.mark.replay` | no | replay | yes |
| Integration | `@pytest.mark.integration` | yes | replay when pipeline/search | yes |

### Fixture modes

| Mode | Env | Where | Behavior |
|------|-----|-------|----------|
| Replay | `AGENTMEM_FIXTURE_MODE=replay` (default) | CI + local | Hit → return; miss → **fail** |
| Record | `AGENTMEM_FIXTURE_MODE=record` | local only | Always live → overwrite fixtures |
| Record missing | `AGENTMEM_FIXTURE_MODE=record-missing` | local only | Replay if exists; else live + write |

Do not run record modes unless you intend to hit live APIs and commit fixture diffs.

### CLI (`pyproject.toml` scripts)

Implemented in `tests/testutils/fixture_cli.py`:

```bash
uv run record-fixtures --replay-only
uv run record-fixtures --integration-only
uv run record-fixtures
uv run verify-fixtures --replay-only
uv run pytest -q                       # full suite; writes replay access manifest
uv run prune-fixtures                  # preview orphans
uv run prune-fixtures --apply
uv run restore-fixtures --latest
```

`record-fixtures` exits if `CI=true`.

### Fixture layout

```
tests/fixtures/
  documents/     # markdown / json corpus
  expected/      # semantic YAML
  llm/           # per-fingerprint JSON
  embeddings/    # per-fingerprint JSON
```

Clients: `tests/testutils/replay_llm.py`, `tests/testutils/replay_embedder.py`, fingerprint helper `tests/testutils/replay.py`.

### Hygiene

Every file under `tests/fixtures/` must be used. `tests/unit/test_zzz_fixture_hygiene.py` checks documents/expected always, and llm/embeddings unused files on a **full** `uv run pytest` (no `-m`, no single-file path).

### Commands

```bash
uv run pytest -m "not integration"    # pure + replay unit
uv run pytest -m integration           # Neo4j + replay
uv run pytest                          # full suite (CI)
uv run ruff check src tests
uv run ruff format --check src tests
```

Integration starts Neo4j 5.26 via testcontainers (`tests/conftest.py`). `docker-compose.agentmem-test.yml` is for **manual** debugging, not CI.

## Invariants and constraints

1. No hand-written `AsyncMock` LLM responses; no hash-based fake embedders.
2. Fixture miss fails (does not skip).
3. No live inference in automated jobs.
4. After prompt/model/embedder changes: local record-missing, review diff, full pytest, delete orphans, commit code + fixtures together.

## Related

- [Setup](setup.md)
- [Project layout](project-layout.md)
- `.cursor/rules/testing-guidelines.mdc`
- `.github/workflows/test.yml`
