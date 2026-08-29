# Project layout

> Where library code, tests, and fixtures live.

## Summary

The installable package is `src/agentmem/`. Tests and fixture CLIs live at the repo root (`pyproject.toml` `dev-mode-dirs`: `src` and `.`).

## How it works

| Path | Purpose |
|------|---------|
| `src/agentmem/` | Library source |
| `tests/` | pytest suite |
| `tests/fixtures/` | Documents, expected YAML, LLM/embedding replay JSON |
| `tests/testutils/` | Replay clients, fixture CLI |
| `docs/` | Published documentation (this tree) |
| `docs/<FEATURE_NAME>/` | Per-feature specs during development (`feature-spec.md`, `implementation-spec.md`, `code-review.md`) |
| `code_samples/` | Reference snippets (not production; pytest `norecursedirs`) |
| `docker-compose.agentmem-test.yml` | Manual Neo4j |

### `src/agentmem/` modules

| Package | Role |
|---------|------|
| `api/` | `KnowledgeBase`, `create_knowledge_base`, `TenantIngestLock`, internal `GraphStore` |
| `models/` | Pydantic DTOs, enums, errors |
| `graph/` | Driver wrapper, schema, Cypher, ingest persist, pre-filter, CRUD |
| `pipeline/` | Normalize, chunk, extract, classify, validate, persist plan, prompts |
| `search/` | Scopes, chunk FTS, hybrid rank, merge, graph hop, materialize, citations |
| `read/` | `get_entity` / `get_fact` / `get_chunk` / `get_document` |
| `clients/` | `LLMClient` / `EmbedderClient` protocols and OpenAI implementations |
| `config.py` | Library default constants |

Public re-exports: `src/agentmem/__init__.py`.

### Tests

| Path | Role |
|------|------|
| `tests/unit/` | Pure logic and `@pytest.mark.replay` |
| `tests/integration/` | `@pytest.mark.integration` + Neo4j |
| `tests/conftest.py` | Replay clients, Neo4j testcontainer, CI fixture-mode guard |
| `tests/helpers.py` | Shared replay model ids / dimensions |

## Related

- [Setup](setup.md)
- [Testing](testing.md)
- [Overview](../architecture/overview.md)
