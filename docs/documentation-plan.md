# Documentation Plan

Plan for open-source documentation: structure, migration from current docs, and verification against the implementation. **Source code is the source of truth**; existing Russian step specs and `knowledge-base-specification.md` are draft material only and will be removed after migration.

---

## 1. Goals and Principles

| Principle | Practice |
|---|---|
| **Code is authoritative** | Every section starts from reading implementation; old specs are idea drafts only |
| **Two audiences** | Integrators (`user/`) vs contributors (`architecture/`, `development/`) |
| **Principles over duplication** | Explain *why* and *how*; link to Pydantic models and modules; minimal inline examples |
| **Progressive disclosure** | Short root `README.md` → `docs/README.md` index → focused deep dives |
| **Accurate for v0.1.0** | Document non-goals and schema-vs-pipeline gaps explicitly (see §5) |

**Language:** all published documentation in **English**.

---

## 2. Target Layout

```
docs/
├── README.md                          # Documentation index (main entry point)
│
├── user/
│   ├── usage-guide.md                 # Renamed from usage.md (refactored)
│   ├── quickstart.md                  # Minimal first ingest + search
│   └── api-reference.md               # Public API summary with model links
│
├── architecture/
│   ├── overview.md                    # Scope, boundaries, non-goals
│   ├── data-model.md                  # Neo4j graph: nodes, edges, indexes
│   ├── ingest-pipeline.md             # Chunk-first pipeline, carry-over, lock
│   ├── search.md                      # Read path: scopes, filters, fusion, graph hop
│   ├── hybrid-ranker.md               # Moved from hybrid-search-reranker.md
│   ├── multi-tenancy.md               # tenant_id, isolation, ingest lock
│   ├── provenance.md                  # source_type / source_actor, citations
│   └── configuration.md               # Constants in config.py
│
├── development/
│   ├── setup.md                       # uv, Neo4j, Docker Compose
│   ├── testing.md                     # Record/replay, pytest markers, CI policy
│   ├── project-layout.md              # src/, tests/, fixtures
│   └── extending.md                   # LLMClient / EmbedderClient protocols
│
└── documentation-plan.md              # This file (remove or move to CONTRIBUTING later)
```

Root **`README.md`** stays brief: one-paragraph pitch, link to `docs/README.md`, minimal test commands.

---

## 3. Document Outlines

### 3.1 `docs/README.md` — index

- One-paragraph library purpose
- Map of all docs with “who it’s for”
- Two paths: **Use the library** → `user/`; **Understand or extend** → `architecture/` + `development/`
- License link (when added)

### 3.2 `user/usage-guide.md` (refactor `usage.md`)

**Keep:**

- Public `KnowledgeBase` surface: ingest, search, read-by-UUID, delete
- Parameter tables for `create_knowledge_base`, `add_document`, `search` — shortened; full fields → links to `src/agentmem/models/`
- Ingest lock, content-hash dedup, progressive disclosure (search → `get_*`)
- Error types: `AgentMemValidationError`, `TenantIngestBusyError`, `NotFoundError`

**Remove or shorten:**

- Large JSON examples (~100 lines) → link to Pydantic models and `tests/integration/test_read_api.py`
- Inline class descriptions (`IngestReport`, etc.) → link to model modules
- Full end-to-end code walkthrough → move to `user/quickstart.md`
- Do **not** document `idempotency_key` / `force` on `add_document` (stubbed in code via `del`)

**Target length:** ~250–350 lines (current file ~647).

### 3.3 `user/quickstart.md` (new)

- Prerequisites: Python ≥3.12, Neo4j 5.x, Docker
- `uv sync`, `docker compose -f docker-compose.agentmem-test.yml up -d`
- One minimal async example: `create_knowledge_base` → `add_document` → `search`
- Pointer to `usage-guide.md` for full coverage

### 3.4 `user/api-reference.md` (new)

Compact method table with links:

| Method | Models | Source |
|---|---|---|
| `add_document` | `IngestReport`, enums | `api/knowledge_base.py`, `pipeline/ingest.py` |
| `search` | `SearchResults`, `SearchFilters` | `search/service.py` |
| `get_entity` / `get_fact` / `get_chunk` / `get_document` | `models/read.py` | `read/service.py` |
| `delete_document` | — | `graph/documents.py` |

Public exports: `src/agentmem/__init__.py`.  
`GraphStore` (`api/graph_store.py`) is internal (tests/tooling only).

### 3.5 `architecture/overview.md` (from old spec §1–2)

- Incremental knowledge base on Neo4j; domain-agnostic
- Chunk-first pipeline (no document-level in-memory batch dedup)
- No LLM on read path
- Multi-tenant via mandatory `tenant_id`
- **Non-goals v1**:
  - No alternate graph backends
  - No multimodal ingestion
  - No LLM reranking or agentic retrieval
  - No automatic document linking or clustering inside the library
  - No dialog turn parser (caller prepares `source_type` + body)
  - No fact temporality — only `ingested_at` and optional `reference_time` on the document
  - In-process ingest lock only (not distributed)

### 3.6 `architecture/data-model.md` (from spec §4 + `graph/schema.py`)

- Nodes: `Document`, `Chunk`, `Entity`
- Relationships: `HAS_CHUNK`, `NEXT_CHUNK`, `MENTIONS`, `RELATES_TO`
- Key properties → links to `models/*.py`
- Indexes and constraints → purpose of each (source: `graph/schema.py`; do not paste full Cypher)
- Per-tenant unique `content_hash` on documents

### 3.7 `architecture/ingest-pipeline.md` (from `pipeline/ingest.py`)

Actual pipeline (differs from older 4-step spec):

```
Normalize document → chunk (LLM splitter) → per chunk:
  1. Entity extract (+ warm-graph hint)
  2. Entity classify (vector candidates + LLM)
  3. [parallel] Entity summary generation ∥ Fact extract + classify
  4. Persist (single Neo4j transaction)
  → carry-over to next chunk
```

Sections:

- Carry-over entities/facts within one document (`CarryOverEntity`, `CarryOverFact`)
- Short IDs in prompts → remap (`pipeline/short_id.py`)
- Domain vocabulary hints (`models/domain_vocabulary.py`)
- Validation gates → `pipeline/validate_*.py`
- Duplicate content rejection at ingest
- Tenant ingest lock (`api/ingest_lock.py`)
- Transactional persist and rollback (`graph/ingest_persist.py`, rollback tests)

One mermaid diagram at stage level (no prompt internals).

### 3.8 `architecture/search.md` (from `search/service.py`)

- Scopes: `chunks`, `facts`, `entities`
- Document provenance / metadata pre-filter (`graph/prefilter.py`, `SearchFilters`)
- Chunk search: FTS + fuzzy rescore + RRF cutoff (`search/chunks.py`, `search/fuzzy.py`)
- Entity/fact search: hybrid ranker (see `hybrid-ranker.md`)
- Cross-scope chunk fusion (`search/merge.py`)
- Graph-hop expansion (`search/graph_hop.py`; default seed k = 0)
- Hit materialization (`search/materialize.py`)
- Cutoff constants in `config.py`

### 3.9 `architecture/hybrid-ranker.md`

Move and lightly update `hybrid-search-reranker.md`. Cross-check constants against `config.py` and `search/hybrid_rank.py`. This file is already the style template: principles + code pointers, no large examples.

### 3.10 `architecture/multi-tenancy.md`, `provenance.md`, `configuration.md`

Short focused docs (~80–120 lines each):

- **multi-tenancy:** `require_tenant_id`, Cypher scoping, isolation tests
- **provenance:** `SourceType`, `source_actor` validation, search/read citations
- **configuration:** table of `config.py` constants; note they are library defaults, not runtime user config

### 3.11 `development/testing.md` (from `knowledge-base-testing-principles.md`)

- Record/replay philosophy
- Pytest markers: `integration`, `replay`
- Fixture CLI scripts (`record-fixtures`, `verify-fixtures`, …)
- CI policy: no live LLM/embeddings on CI
- Real document corpus in `tests/fixtures/documents/`
- Fixture hygiene workflow

### 3.12 `development/setup.md`, `project-layout.md`, `extending.md`

- **setup:** uv, pytest commands, Docker Neo4j
- **project-layout:** `src/agentmem/` modules (pipeline, graph, search, clients, models)
- **extending:** `LLMClient` / `EmbedderClient` protocols; built-in OpenAI clients

---

## 4. Architecture Doc Template

```markdown
# Title

> One-line purpose.

## Summary
2–3 sentences.

## Design decisions
- Why X over Y

## How it works
Stages and flow; links to source modules.

## Invariants and constraints
Numbered list with code references.

## Configuration
Links to config.py where relevant.

## Related
Links to other docs.
```

**Linking rules:**

- Prefer: `` `src/agentmem/models/search.py` — `SearchFilters` ``
- At most one short code citation (5–15 lines) per doc when it clarifies non-obvious behavior
- Integration tests as behavioral proof: `tests/integration/test_*.py`

---

## 5. Spec vs Implementation — Do Not Document Stale Behavior

| Topic | Old spec | Actual implementation |
|---|---|---|
| Temporal facts | Full temporal model | Not a product feature. Documents: `ingested_at` + optional `reference_time`. Facts: `created_at` at persist. Unused fields on `Fact` models are not part of the public contract. |
| Entity summary | Step-13 specs | Implemented; runs in parallel with fact branch (`asyncio.TaskGroup` in `ingest.py`) |
| `idempotency_key` / `force` | API §9 | Parameters in signature but not implemented (`del` in `add_document`) |
| Search ranking | “RRF everywhere” | Chunks: RRF; facts/entities: hybrid ranker |
| Package path | `agentmem/` in cursor rules | Actual layout: `src/agentmem/` |
| Ingest lock | Distributed (future) | v1: in-process `TenantIngestLock` |
| `SearchFilters.entity_types` / `entity_uuids` / `predicates` | Documented as search filters | Fields exist on the model; search path does not apply them. Document as **not applied in v0.1.0** |

---

## 6. Files to Remove After Migration

```
docs/knowledge-base-specification.md
docs/knowledge-base-testing-principles.md
docs/step-0-foundation/ … docs/step-13-entity-summary-generation/
docs/search-fuzzy-fts-rescore/
docs/usage.md                         # after rename → user/usage-guide.md
docs/hybrid-search-reranker.md        # after move → architecture/hybrid-ranker.md
```

### References to update

| File | Change |
|---|---|
| `README.md` | Point to `docs/README.md` |
| `.cursor/rules/project-standards.mdc` | Replace spec paths with `docs/architecture/` |
| `.cursor/skills/code-review/guide.md` | Update authoritative doc paths |
| Internal doc links | Fix anchors after moves |

---

## 7. Phases and Effort

### Phase 0 — Inventory (~0.5 day)

- [x] Walk public API: `__init__.py`, `KnowledgeBase`, `create_knowledge_base`
- [x] Walk ingest end-to-end via `pipeline/ingest.py`
- [x] Walk search via `search/service.py`
- [x] Finalize spec-vs-code gap list (§5)

### Phase 1 — Skeleton (~0.5 day)

- [x] Create `docs/README.md` with full TOC (TODO sections allowed)
- [x] Create `user/`, `architecture/`, `development/`
- [x] Rename `usage.md` → `user/usage-guide.md`
- [x] Move `hybrid-search-reranker.md` → `architecture/hybrid-ranker.md`
- [x] Update root `README.md`

### Phase 2 — User docs (~1 day)

- [x] Refactor `usage-guide.md`
- [x] Write `quickstart.md`
- [x] Write `api-reference.md`

### Phase 3 — Architecture docs (~2–3 days)

- [x] `overview.md`, `data-model.md`
- [x] `ingest-pipeline.md` (with diagram)
- [x] `search.md`
- [x] Review `hybrid-ranker.md`
- [x] `multi-tenancy.md`, `provenance.md`, `configuration.md`

### Phase 4 — Development docs (~1 day)

- [x] `testing.md`
- [x] `setup.md`, `project-layout.md`, `extending.md`

### Phase 5 — Cleanup (~0.5 day)

- [x] Delete step specs and old monolith specs
- [x] Update `.cursor/rules/` and skills
- [x] Grep repo for broken `docs/` links
- [ ] Optional: link checker in CI

### Phase 6 — Verification (~0.5–1 day)

- [x] Section-by-section code review of every doc
- [x] Run `uv run pytest -m "not integration"` to confirm described behavior
- [x] Sanity check: can an integrator use the library from docs alone?

**Estimated total:** 5–7 working days.

---

## 8. Recommended First Step

Start with **Phase 1 + usage-guide refactor**:

1. Immediately useful for OSS visitors
2. `usage.md` is ~80% accurate — needs trim and restructure, not a full rewrite
3. `hybrid-search-reranker.md` already matches target style

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| Docs drift from code again | Architecture docs link to modules; api-reference stays thin |
| usage-guide bloat returns | Examples only in quickstart; shapes → models |
| Temporal facts confusion | Explicit “not yet active” in data-model.md |
| Cursor rules point at deleted specs | Mandatory update in Phase 5 |
