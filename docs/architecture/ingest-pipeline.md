# Ingest pipeline

> Chunk-first extract → classify → persist, with in-document carry-over.

## Summary

`KnowledgeBase.add_document` delegates to `src/agentmem/pipeline/ingest.py` (`run_add_document`). The document is normalized and split once; each chunk then runs entity extract, entity classify, a parallel summary/fact branch, and a single Neo4j write transaction. Chunks of one document are strictly sequential.

## Design decisions

- **Per-chunk persist**, not a document-level in-memory batch. Resolve against the live tenant graph after each chunk so later chunks see earlier writes.
- **Carry-over** of the previous chunk’s target entity/fact set so the LLM emits *changes*, not a full re-extraction of the document.
- **Short IDs in prompts** (`e1`, `e2`, …) remapped to UUIDs after the LLM returns (`src/agentmem/pipeline/short_id.py`).
- **Compensating rollback:** if a later chunk fails after some chunks were persisted, the whole document is deleted (`delete_document`).

## How it works

```mermaid
flowchart TD
  N[Normalize document] --> C[Chunk LLM splitter]
  C --> P[Per chunk sequential]
  P --> E1[Entity extract plus warm-graph hint]
  E1 --> E2[Entity classify]
  E2 --> PAR[Parallel TaskGroup]
  PAR --> S[Entity summary generation]
  PAR --> F[Fact extract then classify]
  S --> W[Persist one Neo4j transaction]
  F --> W
  W --> CO[Carry-over to next chunk]
  CO --> P
```

1. **Lock.** `TenantIngestLock.try_acquire`; on failure raise `TenantIngestBusyError`. Released in `finally`.
2. **Normalize.** Markdown NFC/whitespace/image strip, or JSON flattened to YAML-like text (`src/agentmem/pipeline/normalize.py`). Empty body → `AgentMemValidationError`.
3. **Duplicate check.** SHA-256 `content_hash`; reject if a document with that hash exists for the tenant. Constraint errors on first-chunk persist map to the same validation error.
4. **Chunk.** `src/agentmem/pipeline/chunking.py` — heading splits plus LLM text splitter (`small_llm_model`). Token budgets in `config.py`.
5. **Per chunk:**
   1. **Entity extract** (`src/agentmem/pipeline/extract_entities.py`) with previous-chunk carry-over, optional warm-graph hint (`src/agentmem/pipeline/entity_extract_hint.py` — entity search over chunk text), and domain vocabulary hints.
   2. **Entity classify** (`src/agentmem/pipeline/classify_entities.py`) — same-name and vector candidates + LLM; builds the chunk target entity set (`src/agentmem/pipeline/target_entity_set.py`).
   3. If the target set is empty, skip facts/summaries; persist mentions-empty chunk.
   4. Else **in parallel** (`asyncio.TaskGroup`): entity summary generation (`src/agentmem/pipeline/generate_entity_summaries.py`) and fact extract + classify (`extract_facts.py`, `classify_facts.py`).
   5. **Persist** (`src/agentmem/pipeline/persist_chunk.py` → `src/agentmem/graph/ingest_persist.py`) in one write transaction: document (first chunk only), chunk, `HAS_CHUNK` / `NEXT_CHUNK`, entity creates/updates, `RELATES_TO` create/update/merge, `MENTIONS`.
6. **Carry-over.** `prev_chunk_entities` / `prev_chunk_facts` from the persisted target sets (`CarryOverEntity`, `CarryOverFact` in `src/agentmem/models/extraction.py`).

Domain vocabulary: `src/agentmem/models/domain_vocabulary.py`, formatted in `src/agentmem/pipeline/domain_vocabulary.py`. Caps: `src/agentmem/pipeline/vocab_cap.py`.

Validation gates (deterministic, rejected items become `IngestReport.warnings`): `src/agentmem/pipeline/validate_entity_extract.py`, `validate_entity_classify.py`, `validate_fact_extract.py`, `validate_fact_classify.py`, `validate_entity_summary_gen.py`.

### Entity candidates and renames

Classification sees **every** entity whose canonical name or alias equals the mention's name (up to `ENTITY_SAME_NAME_CANDIDATE_LIMIT`, canonical matches first, then by number of mentions). When only an alias matches, or nothing does, vector candidates are added.

The LLM can rename an entity in two places: an extract `update` and a classify `merge`. `src/agentmem/pipeline/entity_rename.py` accepts a new name only if it is evidently a spelling of the old one (case, punctuation, legal form, honorific, added parenthetical, one-letter difference, acronym; for people also a shorter or fuller form) and no other entity has it. Otherwise:

- extract, names share a word: the update is kept, the name is not changed;
- extract, no common word or the name is taken: the update becomes an insert and goes through classification;
- classify: the merge is kept, the name is not changed. A merge into a candidate of another change item with no common word becomes an insert.

A rejected name is not added to aliases; it is reported in `IngestReport.warnings`. A real rebranding is therefore not picked up automatically.

## Invariants and constraints

1. Chunks of one document run sequentially; concurrent ingest is only across **different** tenants.
2. Extract prompts must not use other documents’ text; carry-over is previous chunk of the **same** document.
3. Persist is one transaction per chunk. Mid-document failure rolls back via `delete_document` (`tests/integration/test_add_document_txn_rollback.py`, `test_add_document_multi_chunk_rollback.py`).
4. Embeddings for new/updated entities and facts are computed at persist (`embedder_client`). Chunks are retrieved at search time via full-text, not chunk embeddings.

## Configuration

Chunking and prompt versions: `MAX_CHUNK_TOKENS`, `CHUNK_*`, `*_PROMPT_VERSION`, `ENTITY_CANDIDATE_K`, `FACT_CANDIDATE_K`, `CLASSIFY_VOCAB_CAP`, `EXTRACTION_MAX_TOKENS` in `src/agentmem/config.py`. See [configuration](configuration.md).

## Related

- [Data model](data-model.md)
- [Multi-tenancy](multi-tenancy.md)
- [Usage guide](../user/usage-guide.md)
- `tests/integration/test_add_document_ingest.py`
- `tests/integration/test_add_document_multi_chunk.py`
