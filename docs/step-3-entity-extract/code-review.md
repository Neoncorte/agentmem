# Code review: step-3-entity-extract

**Date:** 2026-06-27  
**Scope:** uncommitted changes (staged + unstaged)  
**Diff summary:** Introduces dedicated entity-extract pipeline (`extract_entities_from_chunk`, short ID mapper, post-validation, carry-over merge), removes Phase 1 combined extract, wires ingest/persist for entity changes only (facts disabled), and adds graph `EntityWrite` `update` action.

---

## [High] `del chunk_content` causes `UnboundLocalError` on persist

- **Area:** correctness
- **Problem:** `build_chunk_persist_plan` deletes the `chunk_content` parameter then passes it into `IngestPersistPlan`.
- **Evidence:** `src/agentmem/pipeline/persist_chunk.py` — `del chunk_content` (~L56) and `chunk_content=chunk_content` in `IngestPersistPlan(...)` (~L204).
- **Why it matters:** Every chunk persist will crash at plan construction; `add_document` cannot complete after the first LLM extract succeeds.
- **Suggested fix:** Remove `del chunk_content`, or pass `draft.content` through a separate variable (e.g. `content_for_chunk=chunk_content`) before any deletion.
- **Confidence:** high
- **Test coverage:** Any integration ingest test exercising `build_chunk_persist_plan` would fail immediately; add once tests are written.

---

## [High] Combined-extract unit tests not removed/updated — collection errors

- **Area:** tests
- **Problem:** Old unit tests still import deleted symbols (`extract_from_chunk`, `ExtractedEntity`, `validate_extracted_entity`), so pytest collection fails before any new Step 3 tests run.
- **Evidence:** `tests/unit/test_extraction_replay.py` imports `agentmem.pipeline.extract`; `tests/unit/test_extraction_validate.py` imports `ExtractedEntity`, `validate_extracted_entity`. `uv run pytest tests/unit/` reports 2 collection errors. Implementation spec §Testing requires deleting/updating these files.
- **Why it matters:** CI unit suite is broken; Step 3 cannot be validated or merged.
- **Suggested fix:** Delete or rewrite per implementation spec: remove `test_extraction_replay.py`, trim `test_extraction_validate.py` to fact-only gates, add new files (`test_short_id_mapper.py`, `test_entity_extract_validate.py`, `test_carry_over_merge.py`, `test_entity_extract_replay.py`).
- **Confidence:** high
- **Test coverage:** Run `uv run pytest tests/unit/ -q` after fix.

---

## [Medium] Integration tests still assert fact ingestion

- **Area:** tests
- **Problem:** Ingest integration tests expect facts from LLM extract, but Step 3 intentionally sets `facts_created`/`facts_merged`/`facts_rejected` to 0 and removes fact persist.
- **Evidence:** `tests/integration/test_add_document_ingest.py` (`assert report.facts_created >= 1`); `tests/integration/test_add_document_fact_dedup.py` (fact counters and `RELATES_TO` growth); `tests/integration/test_add_document_validation.py` (`facts_rejected`). Implementation spec §Testing lists these updates/deletions.
- **Why it matters:** Integration suite will fail even after the unit collection fix; gives false signal on entity-extract behavior.
- **Suggested fix:** Drop or relax fact assertions; delete `test_add_document_fact_dedup.py`; assert entities + `MENTIONS` only where relevant; record-missing new entity-extract replay fixtures for multi-chunk paths.
- **Confidence:** high
- **Test coverage:** `uv run pytest -m integration` after fixture refresh.

---

## [Medium] Entity `update` persist skips `name_embedding` refresh on rename

- **Area:** graph
- **Problem:** Carry-over updates that change `canonical_name` write the new name to Neo4j but never re-embed; `EntityWrite.name_embedding` stays `None` and the Cypher `update` branch does not SET `name_embedding`.
- **Evidence:** `persist_chunk.py` update branch (~L93–L118) sets `name_embedding=None`; `ingest_persist.py` `update` action (~L194–L215) updates `canonical_name`/`summary`/`aliases` only.
- **Why it matters:** Renamed entities keep stale vectors for fuzzy resolve / search (Step 4 candidate retrieval depends on current name embeddings).
- **Suggested fix:** When `canonical_name` changes on update, embed the new name (same as create path) and SET `name_embedding` in the update Cypher branch.
- **Confidence:** medium
- **Test coverage:** Integration test: ingest multi-chunk rename update, assert embedding vector changes or re-embed call for updated canonical name.

---

## [Medium] Graph name-dedup merge path drops extracted summary from carry-over

- **Area:** correctness
- **Problem:** For entity changes without `uuid`, when `find_entity_by_normalized_name` matches an existing tenant entity, persist merges aliases only and `_record_carry_over` stores the **existing graph** `summary`, not the validated change summary.
- **Evidence:** `persist_chunk.py` merge branch (~L143–L165): `summary=existing.summary` in `EntityWrite`; `_record_carry_over(..., existing.summary)`.
- **Why it matters:** Next chunk's carry-over prompt can show a stale summary even though the LLM returned an updated summary for a tenant-wide name collision; downstream classify/extract may operate on wrong context. Interim stub allows Phase 1 dedup, but carry-over contract (implementation spec: "summary после write") is not met on this path.
- **Suggested fix:** Either treat graph name match with non-empty change summary as an `update` (persist summary + carry-over with change summary), or document/limit stub to carry-over-only updates until Step 4; at minimum set `_record_carry_over` to the change summary when the extract step produced one.
- **Confidence:** medium
- **Test coverage:** Unit test for `build_chunk_persist_plan`: new change without uuid, graph entity exists, assert `persisted_carry_over` reflects change summary (or explicit reject).

---

### Summary

- High: 2
- Medium: 3
- Low: 0

### Top priorities

1. Fix `chunk_content` `UnboundLocalError` in `persist_chunk.py` — blocks all ingest persist.
2. Remove/update broken combined-extract unit tests and add Step 3 unit/replay tests per implementation spec.
3. Update integration tests and replay fixtures for entity-only ingest (no fact assertions).
