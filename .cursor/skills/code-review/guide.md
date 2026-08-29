# agentmem Code Review Guide

Review uncommitted changes as a **Python 3.12+ / asyncio / Neo4j / Pydantic v2** library (`agentmem`). Focus on production-impacting bugs, invariant violations (I1–I9), tenant isolation, pipeline/search contract breaks, graph correctness, concurrency mistakes, and missing high-value tests. Skip style-only comments.

## Priorities

Review in this order:

1. Correctness and pipeline behavior (chunk-first ingest, classify/resolve, persist)
2. Multi-tenancy and data isolation (`tenant_id` on every read/write)
3. Graph layer: Cypher semantics, transactions, schema/index usage
4. Public API compatibility (`KnowledgeBase`, models, typed errors)
5. Search read path (no LLM; hybrid BM25 + vector + RRF + cutoff)
6. Async concurrency (tenant ingest lock, sequential chunks)
7. LLM/embeddings integration (injected clients, `prompt_version`, replay fixtures)
8. Maintainability and test coverage

Do not add praise or generic comments. Prefer a short list of high-value findings. Prefer at most 5 findings. Exceed that only for clear high-impact issues.

## Project assumptions

Unless the code clearly shows otherwise, assume:

- Library layout under `src/agentmem/`: `api/`, `models/`, `graph/`, `pipeline/`, `search/`, `read/`, `clients/`, `config.py`
- Package manager: **`uv`** — dependencies via `uv add`, not hand-edited `pyproject.toml`
- Sole graph store: **Neo4j 5.26+**; every query scoped by `tenant_id`
- Ingest: **chunk-first**, sequential per chunk; one active `add_document` per `tenant_id` (in-process lock)
- Read path: **no LLM** in search; chunks use FTS+fuzzy/RRF, facts/entities use the hybrid ranker
- Tests: unit (pure logic), `@pytest.mark.replay`, `@pytest.mark.integration` — LLM/embeddings via record/replay fixtures only
- Authoritative docs: `docs/architecture/`; testing: `docs/development/testing.md`; public API: `docs/user/api-reference.md`

## Repo-specific review lens

Keep layer boundaries in mind:

| Layer | Review focus |
|-------|----------------|
| `api/` | Thin facade; tenant guards; ingest lock; error mapping |
| `models/` | Pydantic v2 DTOs; no I/O; validation rules for `source_type` / `source_actor` |
| `graph/` | Cypher correctness; `tenant_id` in every match/write; DTO in/out; migrations not ad-hoc |
| `pipeline/` | Extract → classify → (summary ∥ facts) → persist per chunk |
| `search/` | Pre-filter → FTS/vector → hybrid or RRF → cutoff; no LLM |
| `clients/` | Injected interfaces; replay implementations for tests |
| `tests/` | Correct markers; replay fixtures; no hand-written LLM mocks |

### Invariants (must not break)

| ID | Rule |
|----|------|
| I1 | Every `RELATES_TO` has non-empty `source_chunk_uuids` |
| I2 | Fact endpoints appear in fact text (binary: both; unary self-loop: entity name ≥ once) |
| I3 | Unary facts as self-loop `Entity → Entity`; binary facts require distinct endpoints |
| I4 | Entity auto-merge only at high confidence; gray zone → LLM |
| I5 | Semantically same fact → one edge, union `source_chunk_uuids` |
| I6 | No fact validity windows or contradiction-invalidation writes |
| I7 | Extract only from current chunk text |
| I8 | All nodes/edges scoped by `tenant_id` |
| I9 | One active ingest document per `tenant_id` |

## What to check

### 1. Correctness and pipeline

Look for:

- Document-level batch dedup or cross-chunk extraction context (violates chunk-first / I7)
- Skipped or reordered pipeline stages within a chunk
- Validation rejections persisted to graph instead of `IngestReport.warnings`
- Wrong resolve zone behavior (auto-merge below threshold, missing conservative create on LLM timeout)
- Entity summary merge via string concat instead of LLM merge
- Missing or empty `source_chunk_uuids` on persist (I1)
- Provenance copied from document metadata onto facts (should live on `RELATES_TO` only)
- Incorrect handling of `source_type` / required `source_actor` for message types

### 2. Multi-tenancy and isolation

Be strict about:

- Cypher or API paths missing `tenant_id = $tenant_id`
- Composite indexes not starting with `tenant_id`
- Cross-tenant reads/writes via shared caches, global state, or wrong parameter passing
- Search or resolve matching entities/facts across tenants
- Integration tests that do not assert tenant isolation when graph access changes

### 3. Graph layer and persistence

Check for:

- Raw driver records leaked outside `graph/` instead of DTOs
- Writes split across calls without clear transaction boundaries
- Schema/index changes outside versioned migrations
- Document body stored on `Document` (text belongs on `Chunk.content` only)
- Unbounded queries or full-graph scans per chunk/tenant
- Deletes/updates that orphan chunks, facts, or embeddings
- Parameterized Cypher broken on empty collections

### 4. Public API and models

Check for:

- Breaking changes to `KnowledgeBase` public methods or return types (`docs/user/api-reference.md`)
- Missing typed errors (`TenantIngestBusyError`, `AgentMemValidationError`, …) or dropped `tenant_id` on errors
- Pydantic model changes that break callers or replay fixture fingerprints unintentionally
- New config knobs without conservative defaults (`docs/architecture/configuration.md`)

### 5. Search read path

Check for:

- LLM or cross-encoder calls in search/rerank
- Missing pre-filter via `SearchFilters` / `allowed_chunk_uuids`
- Wrong primary result unit (must favor `ChunkHit`)
- RRF vs hybrid-ranker mix-up (chunks/cross-scope use RRF; facts/entities use hybrid ranker)
- Embedding or BM25 queries not scoped by tenant or allowed chunks

### 6. Async and concurrency

Check for:

- Missing or incorrectly scoped tenant ingest lock in `add_document`
- Parallel chunk processing within one document
- Lock held during unrelated slow work (e.g. unbounded LLM without release strategy)
- Shared mutable state in module globals or long-lived objects
- Search taking ingest lock unnecessarily

### 7. LLM, embeddings, and fixtures

Check for:

- Direct OpenAI/network calls in pipeline code instead of injected clients
- Prompt text changes without `prompt_version` bump
- Hand-written LLM mocks in tests instead of replay fixtures
- Fixture fingerprint tied to test name instead of request content
- `record` mode assumptions that break CI replay policy

### 8. Performance and resources

Check for:

- N+1 graph round-trips per entity/fact in resolve or persist loops
- Embedding every unchanged entity on merge
- Loading full tenant graph for fuzzy resolve where indexed lookup suffices
- Unbounded in-memory structures during ingest
- Missing timeouts on LLM calls in gray-zone resolve

### 9. Maintainability

Look for:

- Business logic in `api/` or Cypher in `pipeline/` / `search/` (layer bleed)
- Duplicated validation or fuzzy scoring diverging from existing pure functions
- Broad refactors unrelated to the feature diff
- Misleading names hiding side effects (especially persist vs resolve)

### 10. Tests

If tests are present, check whether they cover:

- Changed invariant or validation rules (unit tests, no I/O)
- Graph persist/search/lock behavior (`@pytest.mark.integration`)
- Prompt or model output shape changes (`@pytest.mark.replay` + fixtures)
- End-to-end ingest/search regressions on corpus docs (`@pytest.mark.integration`) when behavior is user-visible

If tests are missing, suggest only the **highest-value** tests:

- Pure logic → unit
- Cypher/tenant/lock → integration + replay
- Prompt change → replay fixture update (`record-missing` locally)

## Output format

For each issue:

```md
## [Severity] Short title

- **Area:** correctness | tenancy | graph | api | search | concurrency | llm | performance | maintainability | tests
- **Problem:** what is wrong
- **Evidence:** file/class/method/line or changed behavior that supports the finding
- **Why it matters:** user-visible, data-integrity, isolation, or operability impact in 1–2 lines
- **Suggested fix:** concrete change
- **Confidence:** high | medium | low
- **Test coverage:** existing gap or specific test to add, if relevant

---
```

Separate every finding with `---` on its own line.

Reference violated invariants as **I1–I9** when applicable.

## Severity guide

- **High** — likely incorrect behavior, invariant break, tenant leak, silent wrong merge, or public contract break
- **Medium** — important issue worth fixing before tests/merge
- **Low** — smaller issue or worthwhile cleanup

Do not inflate severity.

## Review rules

- Be specific and evidence-based
- Prefer concrete fixes over general advice
- Review only the effective diff and directly impacted code
- Consider cross-layer impact when models, graph queries, or `KnowledgeBase` API change
- Do not suggest large rewrites unless clearly necessary
- Do not spend review space on formatting unless it affects readability or correctness
- Be direct and actionable

## Final summary

End the report with:

```md
### Summary

- High: X
- Medium: X
- Low: X

### Top priorities

1. ...
2. ...
3. ...
```
