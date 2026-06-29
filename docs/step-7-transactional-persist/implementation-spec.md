# IMPL: Step 7 — Transactional persist refactor

## Ссылка на спецификацию

[`docs/step-7-transactional-persist/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.6.2, §6.7, §4.2 (`MENTIONS`), §9.1.1 (compensating rollback), инварианты I1, I3, I5, I7, I8, I9.

**Предпосылка:** Steps 3–6 реализованы; `build_chunk_persist_plan` уже пишет entities (classify batch), но facts — stub (`facts=[]`), `MENTIONS` берёт все `target_entities` (баг), `IngestReport.facts_*` всегда 0.

---

## Graph layer (`src/agentmem/graph/ingest_persist.py`)

Persist path — **только** через `persist_ingest_plan(tx, plan)` в одной write-транзакции на chunk (уже wired в `ingest.py` → `graph.execute_write`).

| Изменение | Детали |
|-----------|--------|
| Удалить `EntityWrite.action == "merge"` | Ветка Phase 1 exact-dedup; classify pipeline использует только `create` / `update` |
| Добавить `FactWrite.action == "update"` | PATCH `RELATES_TO`: `fact`, `predicate`, `fact_hash`, `fact_embedding` (coalesce embedding), `reference_time` из plan |
| Сохранить `FactWrite.action == "merge"` | Provenance union для classify `unchanged` — без patch текста |
| Порядок в txn | без изменений: Document (index=0) → Chunk → `NEXT_CHUNK` → **entities** → **facts** → **MENTIONS** |

### Cypher — fact update

```cypher
MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
SET r.fact = $fact,
    r.predicate = $predicate,
    r.fact_hash = $fact_hash,
    r.fact_embedding = coalesce($fact_embedding, r.fact_embedding),
    r.reference_time = $reference_time
```

`find_fact_by_dedup_key` и graph CRUD в `facts.py` — **не** использовать на persist path (classify-only).

---

## Pipeline (`src/agentmem/pipeline/`)

### Чистая логика — `persist_chunk.py` (рефактор)

Вынести pure helpers (unit-testable, без I/O):

```python
def mention_entity_uuids_from_classified(
    classified: list[ClassifiedEntityChange],
) -> list[str]:
    """Все uuid classify batch (insert | update | unchanged)."""

def build_entity_writes_for_classified(
    classified: list[ClassifiedEntityChange],
    *,
    existing_by_uuid: dict[str, Entity],  # только для update
) -> tuple[list[EntityWrite], int, int]:
    """Returns (writes, entities_created, entities_merged)."""

def build_fact_writes_for_classified(
    classified: list[ClassifiedFactChange],
    *,
    chunk_uuid: str,
    existing_by_uuid: dict[str, Fact],  # только для update
) -> tuple[list[FactWrite], int, int]:
    """Returns (writes, facts_created, facts_merged)."""

def collect_embedding_batch(
    entity_writes: list[EntityWrite],
    fact_writes: list[FactWrite],
    *,
    existing_entities: dict[str, Entity],
    existing_facts: dict[str, Fact],
) -> tuple[list[str], list[tuple[str, int, str]]]:
    """Один список texts + индексы (kind, write_index, field)."""
```

| Classify `action` | Entity graph write | Fact graph write | Counter |
|-------------------|-------------------|------------------|---------|
| `insert` | `EntityWrite(create)` | `FactWrite(create)` + `source_chunk_uuids: [chunk_uuid]` | `*_created += 1` |
| `update` | `EntityWrite(update)` + aliases при rename | `FactWrite(update)` + re-embed если `fact` изменился | `*_merged += 1` |
| `unchanged` | **нет** | `FactWrite(merge)` — union `source_chunk_uuids` | entity: **нет**; fact: `facts_merged += 1` |

**Carry-through** (в `target_*`, но **не** в `classified`) — без graph writes и без `MENTIONS` на этом chunk.

#### Embeddings (§6.7)

- **Один** `embedder_client.embed(texts)` на chunk после сборки writes.
- Тексты: new/changed `canonical_name` (entity insert; update при смене name); new/changed `fact` (insert; update при смене текста).
- Chunk content **не** embed'ится.
- Candidate-retrieval embeds (Steps 4, 6) остаются отдельными вызовами **до** persist — не объединять с persist batch.

#### `build_chunk_persist_plan` — оркестрация

```python
async def build_chunk_persist_plan(
    session: AsyncSession,
    *,
    tenant_id: str,
    ...
    classified: list[ClassifiedEntityChange],
    target_entities: list[CarryOverEntity],  # carry-over state; не для MENTIONS
    classified_facts: list[ClassifiedFactChange],
    target_facts: list[CarryOverFact],       # carry-over state; не для fact writes
    embedder_client: EmbedderClient,
) -> ChunkPersistOutcome:
```

1. Graph **read** (вне txn, до plan): `get_entity` для каждого entity `update`; `get_fact` для каждого fact `update`.
2. `build_entity_writes_for_classified` → counters.
3. `build_fact_writes_for_classified` — только по `classified_facts`; `compute_fact_hash(fact)` на insert/update; `valid_at` / `invalid_at` = `None`.
4. `collect_embedding_batch` → `embed()` → проставить `name_embedding` / `fact_embedding`.
5. `mention_entity_uuids = mention_entity_uuids_from_classified(classified)`.
6. `IngestPersistPlan(..., entities=..., facts=..., mention_entity_uuids=...)`.

**Удалить** поле `persisted_carry_over` из `ChunkPersistOutcome` — ingest уже берёт carry-over из `classify_result.target_entities` / `fact_classify_result.target_facts`.

Unary facts (I3): endpoints из `ClassifiedFactChange.source_uuid` / `target_uuid` (self-loop уже на extract/classify).

### Ingest wiring — `ingest.py`

| Изменение |
|-----------|
| Агрегировать `outcome.facts_created`, `outcome.facts_merged`, `outcome.facts_rejected` в `IngestReport` |
| `facts_rejected` — 0, пока pipeline не считает rejected facts отдельно (feature spec) |
| Compensating `delete_document` при partial multi-chunk — **без изменений** (§9.1.1) |

Lock / tenant guard — без изменений (I9).

---

## Ревизия Phase 1 (cleanup)

После реализации persist — удалить мёртвый interim-код, не используемый steps 3–6 path.

| Артефакт | Действие | Обоснование |
|----------|----------|-------------|
| `pipeline/resolve.py` | **удалить** | `ResolvedEntity` / `ResolvedFact` — Phase 1 exact resolve; нигде не импортируется |
| `pipeline/carry_over.py` + `tests/unit/test_carry_over_merge.py` | **удалить** | Superseded `target_entity_set.py`; ingest не вызывает `build_next_carry_over` |
| `ChunkPersistOutcome.persisted_carry_over` | **удалить** | Stub Step 3; carry-over = classify target sets |
| `ingest_persist.EntityWrite.action == "merge"` | **удалить** | Phase 1 entity exact merge |
| `tests/unit/test_exact_resolve.py` | **переименовать** → `test_normalize_dedup_helpers.py` | Тестирует только `normalize_entity_name` / `compute_fact_hash`, не resolve |
| Combined extract | уже удалён | `test_combined_extract_module_removed` — оставить как guard |

**Оставить без изменений:** `normalize.py` (`compute_fact_hash`, `normalize_entity_name`) — используются classify и persist; `find_fact_by_dedup_key` в graph layer — CRUD helper, не persist path.

**Проверка после cleanup:** `rg 'resolve\.py|build_next_carry_over|action=\"merge\"'` по `src/` — только fact provenance merge в `ingest_persist`.

---

## Публичный API (`KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | `IngestReport`: ненулевые `facts_created` / `facts_merged` при insert/merge writes; entity counters — без изменений семантики |

---

## Тестирование

| Слой | Файл(ы) | Маркер | Что проверяем |
|------|---------|--------|---------------|
| Unit (pure) | `tests/unit/test_persist_chunk_plan.py` | — | MENTIONS только classify batch; carry-through без writes; fact insert/update/unchanged → writes + counters; unified embed batch indexing |
| Unit (pure) | `tests/unit/test_normalize_dedup_helpers.py` | — | rename из `test_exact_resolve.py` |
| Integration | `tests/integration/test_add_document_ingest.py` | `@pytest.mark.integration` | `facts_created >= 1` для `company_info.json`; assert fact по `fixtures/expected/company_info.yaml` |
| Integration | `tests/integration/test_add_document_multi_chunk.py` | `@pytest.mark.integration` | facts persist across chunks; carry-through fact без provenance union; entity carry-through без лишних `MENTIONS` |
| Integration | `tests/integration/test_add_document_fact_*.py` | `@pytest.mark.integration` | убрать `facts_* == 0`; smoke persist |
| Integration | `tests/integration/test_delete_document_cascade.py` | `@pytest.mark.integration` | после persist facts — cascade по §9.1.1 (уже есть; убедиться что facts создаются) |

### Record/replay

Persist path — **без LLM**. Новые embedding fixtures возможны при изменении persist batch composition (entity + fact texts в одном вызове на chunk) — локально `AGENTMEM_FIXTURE_MODE=record-missing`, review diff, full `uv run pytest`.

### Regression helpers

Расширить `tests/helpers.py` при необходимости: `list_facts_for_tenant`, assert `source_chunk_uuids` на `RELATES_TO`.

---

## Шаги реализации

- [ ] 1. `ingest_persist.py`: fact `update` Cypher; удалить entity `merge`
- [ ] 2. Pure helpers + refactor `persist_chunk.py`: entities (fix MENTIONS), facts, unified embed batch, counters
- [ ] 3. `ingest.py`: wire `facts_*` counters в `IngestReport`
- [ ] 4. Phase 1 cleanup: `resolve.py`, `carry_over.py`, `persisted_carry_over`, rename test file
- [ ] 5. Unit: `test_persist_chunk_plan.py`
- [ ] 6. Integration: обновить assertions (`facts_created`, `RELATES_TO`, multi-chunk provenance / MENTIONS scenarios из feature spec)
- [ ] 7. Record/replay fixtures при необходимости (embed batch)
- [ ] 8. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 8: alias index cache refresh on persist.
- Step 9: fact candidate retrieval hardening.
- Step 11: `valid_at` / `invalid_at`, temporal invalidation.
- Step 14: idempotency / `content_hash` skip.
- Step 15: predicate vocabulary cap.
- Step 18: citation / anti-hallucination gates.

## Открытые вопросы

Нет.
