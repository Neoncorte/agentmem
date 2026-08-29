# IMPL: [Feature / entity name]

## Specification reference
[`docs/<FEATURE_NAME>/feature-spec.md` or relevant page under `docs/architecture/`]

---

<!-- Include only sections with changes. Omit sections with no changes. -->

## Graph (Neo4j)

### New / changed nodes and relationships
[Labels, key properties, relationships]

| Element | Change | Properties / direction |
|---------|--------|------------------------|
| `Document` / `Chunk` / `Entity` / `Fact` / … | new / changed | … |

### Indexes and constraints
[Composite indexes with `tenant_id` first; vector/fulltext]

### Schema migration
[File: `agentmem/graph/...` or `migrations/neo4j/NNNN_description.cypher`]
[Briefly: what is created / changed]

---

## Models (`agentmem/models/`)

### New / changed Pydantic models
[Model name — key fields, enums, validation]

### Errors
[New or changed exceptions from `AgentMemError` — fields such as `tenant_id`, `active_document_uuid`, etc.]

---

## Graph layer (`agentmem/graph/`)

[Methods accept and return DTOs; every query uses `$tenant_id`.]

| Method | Purpose |
|--------|---------|
| `async def ...` | … |

### Cypher (key fragments)
[Non-trivial MATCH/MERGE/CREATE only]

---

## Pipeline / Search (`agentmem/pipeline/` | `agentmem/search/`)

### Pure logic (no I/O)
[validate / fuzzy / temporal / normalize functions — signatures and rules]

### Orchestration
[How it fits into ingest (Extract → Validate → Resolve → Temporal → Persist) or search (pre-filter → BM25 + vector → RRF → cutoff)]

| Function / class | Pipeline stage | Summary |
|------------------|----------------|---------|
| … | extract / validate / resolve / persist / search | … |

### LLM and embeddings (`agentmem/clients/`)
[Whether new prompts are needed; `prompt_version` (bump when text changes); structured output schema]

### Defaults (`agentmem/config.py`)
[Library constants with defaults; runtime values via DI at the caller]

---

## Public API (`agentmem/api/` — `KnowledgeBase`)

| Method | Input | Output | Lock / async |
|--------|-------|--------|--------------|
| `async def ...` | … | … | ingest lock / no lock |

[New methods or changes to existing ones; see `docs/user/api-reference.md`]

---

## Testing

| Layer | File(s) | Marker | Fixtures / Neo4j |
|-------|---------|--------|------------------|
| Unit (pure) | `tests/unit/...` | — | none |
| Unit (replay) | `tests/unit/...` | `@pytest.mark.replay` | LLM/embeddings record-replay |
| Integration | `tests/integration/...` | `@pytest.mark.integration` | Neo4j + replay; corpus docs in `fixtures/documents/` |

### Record/replay
[Whether fixture recording is needed; if `prompt_version` changed → locally `AGENTMEM_FIXTURE_MODE=record-missing`]

### Regression corpus (if applicable)
[~10 docs in `tests/fixtures/documents/`; semantic YAML in `fixtures/expected/` — covered by integration, not a separate layer]

---

## Implementation steps

- [ ] 1. Neo4j schema migration and indexes
- [ ] 2. Pydantic models and errors
- [ ] 3. Graph layer — methods and Cypher
- [ ] 4. Unit tests for pure logic
- [ ] 5. Pipeline / search — business logic
- [ ] 6. Replay tests (+ record fixtures if needed)
- [ ] 7. `KnowledgeBase` — wiring, tenant guard, ingest lock
- [ ] 8. Integration tests (Neo4j)
- [ ] 9. Run: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Out of scope
[Boundaries of this iteration — what is not in the plan. No history of rejections or references to deleted drafts.]

## Open questions
[Unresolved decisions that affect implementation]
