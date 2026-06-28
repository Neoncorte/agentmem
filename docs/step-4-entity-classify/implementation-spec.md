# IMPL: Step 4 — Pipeline step 2: classify entities

## Ссылка на спецификацию

[`docs/step-4-entity-classify/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4.2, §6.5.1 (step 2 gates), §6.6.1, инварианты I4, I8, I9.

**Предпосылка:** Step 3 реализован (`extract_entities_from_chunk`, interim persist по `entity_changes`, carry-over через `build_next_carry_over`).

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Entity` / остальное | **без изменений** | Step 4 — read для candidate retrieval; persist — stub через существующий `ingest_persist` |

### Индексы и ограничения

Без изменений (reuse `entity_aliases`, `entity_name_embedding`, fulltext).

### Миграция схемы

Без изменений.

---

## Модели (`src/agentmem/models/`)

### Новые / изменённые Pydantic-модели

**Изменить** — `models/extraction.py`:

| Модель | Изменение |
|--------|-----------|
| `CarryOverEntity` | добавить `entity_type: str \| None = None` — target set / carry-over между chunks |

**Новые** — `models/extraction.py` (или `models/entity_classify.py`):

| Модель | Поля | Назначение |
|--------|------|------------|
| `EntityClassifyCandidate` | `uuid`, `name`, `summary`, `entity_type` | DTO candidate retrieval → prompt |
| `EntityClassifyLLMItem` | `action: Literal["insert","update","unchanged"]`, `id: str \| None`, `name`, `summary`, `entity_type: str \| None` | Structured output schema |
| `EntityClassifyLLMResponse` | `entities: list[EntityClassifyLLMItem]` | Root для `complete_json` |
| `ClassifiedEntityChange` | `action`, `uuid`, `name`, `summary`, `entity_type: str \| None` | После post-validation; full uuid |
| `EntityClassifyResult` | `target_entities: list[CarryOverEntity]`, `warnings: list[str]` | Выход classify step |

Обновить `models/__init__.py`.

### Ошибки

Без новых типов. Rejected items → `EntityClassifyResult.warnings`.

---

## Graph layer (`src/agentmem/graph/`)

| Метод | Назначение |
|-------|------------|
| `find_entity_by_normalized_name(session, tenant_id, normalized) -> Entity \| None` | Exact + alias short-circuit для candidate retrieval |
| `list_distinct_entity_types(session, tenant_id) -> list[str]` | Soft vocabulary для classify prompt |

---

## Search reuse (`src/agentmem/search/entities.py`)

Vector-часть candidate retrieval **не дублирует Cypher** — вызывает `search_entities(session, tenant_id, query_embedding, limit=k)` (тот же read-path vector search по `Entity.name_embedding`).

---

## Pipeline (`src/agentmem/pipeline/classify_entities.py`)

### Candidate retrieval — `retrieve_entity_candidates`

Per item, **без LLM**:

1. **Exact:** `find_entity_by_normalized_name` (canonical + aliases) → если найден, return `[candidate]` (vector **не** вызывается).
2. **Иначе vector:** `search_entities` — embed `change.name` только для items без exact match; top-**K = 3**.

Порядок: exact **или** vector (не оба).

### Чистая логика (без I/O)

#### ID mapper — расширить `pipeline/short_id.py`

| Функция | Сигнатура | Правило |
|---------|-----------|---------|
| `build_classify_id_mapper` | `(candidates, carry_over, changes: list[EntityExtractChange]) -> CarryOverIdMapper` | Union uuid → prompt `id`; collision → `AgentMemValidationError` |

Mapper покрывает: graph candidates, `prev_chunk_entities`, document-local `change.uuid`.

#### Post-validation — `pipeline/validate_entity_classify.py`

```python
def validate_entity_classify_batch(
    items: list[_RemappedClassifyItem],
    *,
    id_mapper: CarryOverIdMapper,
    matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> tuple[list[ClassifiedEntityChange], list[str]]:
```

| Gate | Реализация |
|------|------------|
| `insert` | `id` MUST be null |
| `update` / `unchanged` | `id` MUST resolve в mapper; orphan → reject + warning |
| Name | non-empty после strip |
| Summary | non-empty; `len ≤ MAX_ENTITY_SUMMARY_LENGTH` (500) |
| Invalid action | reject |

Remap: `remap_classify_llm_ids(items, id_mapper)` — аналог extract; поле `resolved_uuid: str | None`.

#### Target entity set — `pipeline/target_entity_set.py`

```python
def build_chunk_target_entity_set(
    prev_chunk_entities: list[CarryOverEntity],
    changes: list[EntityExtractChange],
    classified: list[ClassifiedEntityChange],
    *,
    matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> list[CarryOverEntity]:
```

| Случай | Поведение |
|--------|-----------|
| `changes` пуст | return `prev_chunk_entities` (no-op) |
| Carry-through | entities из `prev`, не затронутые changes (uuid в `changed_uuids` или normalized name новых без uuid) |
| `insert` | `CarryOverEntity(uuid=uuid4(), name, summary, entity_type)` |
| `update` | patch `{name, summary, entity_type}` на resolved uuid |
| `unchanged` | resolved entity **без patch** — поля из `matched_entities[uuid]` (graph/carry-over), не из LLM output |

Return: **carry-through ∪ classified records** (порядок: carry-through, затем classified в порядке batch).

### Оркестрация

| Функция | Этап | Кратко |
|---------|------|--------|
| `retrieve_entity_candidates` | candidate retrieval | exact (`find_entity_by_normalized_name`) + `search_entities` → K=3 |
| `retrieve_candidates_for_changes` | candidate retrieval | per change: normalize → embed name → `retrieve_entity_candidates` |
| `classify_entities_from_chunk` | classify (step 2) | no-op если changes пуст; иначе retrieval + LLM + validate + target set |
| `build_entity_classify_messages` | prompt | changes + candidates + optional entity_types vocabulary |
| `build_chunk_persist_plan` | persist (stub) | **classify decisions**, не exact dedup |

#### `classify_entities_from_chunk` — `pipeline/classify_entities.py`

```python
async def classify_entities_from_chunk(
    *,
    session: AsyncSession,
    llm_client: LLMClient,
    embedder_client: EmbedderClient,
    tenant_id: str,
    changes: list[EntityExtractChange],
    prev_chunk_entities: list[CarryOverEntity],
) -> EntityClassifyResult:
```

1. Если `not changes` → `EntityClassifyResult(target_entities=prev_chunk_entities)`.
2. `candidates_by_change = await retrieve_candidates_for_changes(...)`.
3. `id_mapper = build_classify_id_mapper(flatten candidates, prev_chunk_entities, changes)`.
4. `entity_types = await list_distinct_entity_types(session, tenant_id)` (MAY empty).
5. LLM batch: `complete_json(..., EntityClassifyLLMResponse)` — без `max_tokens` (batch может содержать много items; лимит — на стороне модели/клиента по умолчанию).
6. Remap + `validate_entity_classify_batch`.
7. `target_entities = build_chunk_target_entity_set(...)`.
8. Return `EntityClassifyResult(target_entities=..., warnings=...)`.

#### Prompt — `pipeline/prompts/entity_classify.py`

| Константа | Значение |
|-----------|----------|
| `ENTITY_CLASSIFY_PROMPT_VERSION` | `"v1"` |

Payload per change item: `{name, summary, candidates: [{id, name, summary, entity_type?}]}`; carry-over block **не** batch'ится в LLM (только в mapper). Soft vocabulary: distinct `entity_types` tenant'а (optional list). Summary policy: soft target `ENTITY_SUMMARY_SOFT_LIMIT` (~400 chars); consolidated merge в output. Schema field **`id`** only (не `match_uuid`, не full uuid).

#### Persist stub — `pipeline/persist_chunk.py`

Заменить вход `entity_changes: list[EntityExtractChange]` на classify output:

```python
classified: list[ClassifiedEntityChange],
target_entities: list[CarryOverEntity],
```

| `action` | Persist |
|----------|---------|
| `insert` | `EntityWrite(action="create", entity_uuid=classified.uuid, ..., entity_type=...)` |
| `update` | `EntityWrite(action="update", ...)` + aliases при смене canonical name |
| `unchanged` | без entity write; uuid в `mention_entity_uuids` |

Удалить Phase 1 exact dedup loop (`find_entity_by_normalized_name` merge). `persisted_carry_over` = `target_entities` после persist (uuid inserts уже заданы classify).

#### Ingest wiring — `pipeline/ingest.py`

```python
extract_result = await extract_entities_from_chunk(...)
classify_result = await classify_entities_from_chunk(
    session, llm_client, embedder_client, tenant_id,
    changes=extract_result.changes,
    prev_chunk_entities=prev_chunk_entities,
)
warnings.extend(extract_result.warnings + classify_result.warnings)
outcome = await build_chunk_persist_plan(..., classified=..., target_entities=classify_result.target_entities)
prev_chunk_entities = classify_result.target_entities  # не build_next_carry_over
```

Counters: `entities_created` / `entities_merged` — по classify `insert` / `update`; `unchanged` + carry-through — merge counter не увеличивают write.

**Удалить** использование `build_next_carry_over` из ingest (файл можно оставить для unit tests Step 3 или удалить после переноса carry-through логики в `target_entity_set.py`).

### LLM и embeddings

Протокол без изменений. Основная `model` LLM-клиента (не `small_llm_model`). Embedder — только для candidate vector retrieval (name per change).

### Дефолты (`src/agentmem/config.py`)

| Константа | Значение | Назначение |
|-----------|----------|------------|
| `MAX_ENTITY_SUMMARY_LENGTH` | `500` | hard gate: длина entity summary (поднять с 300; per-chunk extract — отдельная константа Step 3) |
| `ENTITY_SUMMARY_SOFT_LIMIT` | `400` | soft target длины summary в prompt |
| `ENTITY_CLASSIFY_PROMPT_VERSION` | `"v1"` | bump при изменении prompt/schema |
| `ENTITY_CANDIDATE_K` | `3` | cap candidate retrieval per change item |

`max_tokens` для batch LLM calls (extract, classify) — **не задаём** в pipeline.

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | ingest: extract → **classify** → persist; carry-over = classify target set |

Сигнатура / `IngestReport` — без новых полей (counter semantics уточняются в Step 14).

Lock / tenant guard — без изменений (I9).

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures |
|------|---------|--------|----------|
| Unit (pure) | `tests/unit/test_entity_classify_validate.py` | — | все reject/accept сценарии feature spec |
| Unit (pure) | `tests/unit/test_target_entity_set.py` | — | carry-through, insert/update/unchanged, empty changes no-op |
| Unit (pure) | `tests/unit/test_classify_id_mapper.py` | — | collision, candidate + carry-over union |
| Unit (replay) | `tests/unit/test_entity_classify_replay.py` | `@pytest.mark.replay` | fixed changes + candidates payload |
| Integration | `tests/integration/test_add_document_*.py` | `@pytest.mark.integration` | ingest через classify; multi-chunk carry-over из target set |

Candidate retrieval: mock graph в unit **или** `@pytest.mark.integration` с seeded entities (минимум — integration smoke для exact + vector path).

### Record/replay

1. Prompt + schema + `ENTITY_CLASSIFY_PROMPT_VERSION`.
2. `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_entity_classify_replay.py -m replay`.
3. Обновить multi-chunk integration fixtures (новый LLM call per chunk с non-empty changes).

---

## Шаги реализации

- [ ] 0. **Cleanup Step 3:** убрать `ENTITY_EXTRACT_MAX_TOKENS` из `config.py`; в `extract_entities.py` вызывать `complete_json(...)` без `max_tokens`. При изменении replay fingerprint — перезаписать entity-extract fixtures (`record-missing`).
- [ ] 1. `config.py`: поднять `MAX_ENTITY_SUMMARY_LENGTH` до 500; добавить `ENTITY_SUMMARY_SOFT_LIMIT`, `ENTITY_CLASSIFY_PROMPT_VERSION`, `ENTITY_CANDIDATE_K`; per-chunk extract summary — отдельная константа (если ещё не вынесена)
- [ ] 2. Models: extend `CarryOverEntity`; classify DTOs; `__init__.py`
- [ ] 3. Graph: `list_distinct_entity_types`; pipeline: `retrieve_entity_candidates` (reuse `search_entities`)
- [ ] 4. `short_id.build_classify_id_mapper` + unit tests
- [ ] 5. `validate_entity_classify.py` + `target_entity_set.py` + unit tests
- [ ] 6. `prompts/entity_classify.py` + `classify_entities.py`
- [ ] 7. Refactor `persist_chunk.py`: classify-driven writes
- [ ] 8. Refactor `ingest.py`: classify step; target-set carry-over
- [ ] 9. Replay tests + fixtures
- [ ] 10. Integration test updates
- [ ] 11. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 5–6: extract/classify facts.
- Step 7: single Neo4j transaction, embeddings batch refactor, полный persist.
- Step 8: candidate retrieval hardening (K tuning, alias cache).
- Tunable fallback «invalid classify → insert».
- I7 substring gates (Step 18).

## Открытые вопросы

Нет.
