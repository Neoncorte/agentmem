# IMPL: Step 6 — Pipeline step 4: classify facts

## Ссылка на спецификацию

[`docs/step-6-fact-classify/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4.4, §6.5.1 (step 4 gates), §6.6.1, инварианты I4, I5, I8, I9.

**Предпосылка:** Step 5 реализован (`extract_facts_from_chunk`, `FactExtractChange`, `prev_chunk_facts` stub в ingest).

---

## Модели (`src/agentmem/models/`)

**Изменить** — `models/extraction.py`:

| Модель | Изменение |
|--------|-----------|
| `CarryOverFact` | добавить `predicate: str` — target set / carry-over между chunks |

**Новые** — `models/extraction.py`:

| Модель | Поля | Назначение |
|--------|------|------------|
| `FactClassifyCandidate` | `uuid`, `fact`, `predicate`, `source_uuid`, `target_uuid` | DTO candidate retrieval → prompt |
| `FactClassifyLLMItem` | `action`, `id: str \| None`, `fact`, `predicate` | Structured output schema |
| `FactClassifyLLMResponse` | `facts: list[FactClassifyLLMItem]` | Root для `complete_json` |
| `ClassifiedFactChange` | `action`, `uuid`, `fact`, `predicate`, `source_uuid`, `target_uuid` | После post-validation |
| `FactClassifyResult` | `target_facts`, `classified`, `warnings` | Выход classify step |

Обновить `models/__init__.py`. Тесты/fiktures с `CarryOverFact` — добавить `predicate`.

### Ошибки

Без новых типов. Rejected items → `FactClassifyResult.warnings`.

---

## Graph layer (`src/agentmem/graph/`)

| Метод | Назначение |
|-------|------------|
| `find_fact_by_hash_in_group(session, tenant_id, source_uuid, target_uuid, fact_hash) -> Fact \| None` | Exact short-circuit: `fact_hash` в группе `(source, target)`, tenant-scoped |
| `list_distinct_predicates(session, tenant_id) -> list[str]` | **reuse** — soft vocabulary для prompt |

---

## Search reuse (`src/agentmem/search/facts.py`)

Vector-часть candidate retrieval вызывает `search_facts(session, tenant_id, query_embedding, limit=k)`; hits **фильтруются** по `(source_uuid, target_uuid)` change item; cap **K = 3** после фильтра (§6.6.1).

---

## Pipeline (`src/agentmem/pipeline/`)

### Candidate retrieval — `classify_facts.py`

Per change item, **без LLM**:

1. **Exact:** `compute_fact_hash(change.fact)` → `find_fact_by_hash_in_group` → если найден, return `[candidate]` (vector **не** вызывается).
2. **Иначе vector:** embed `change.fact` → `search_facts` → filter by endpoints → top-**K = 3**.

Batch embed только для items без exact match (как entity classify).

### Чистая логика (без I/O)

#### ID mapper — `short_id.py`

| Функция | Сигнатура |
|---------|-----------|
| `build_fact_classify_id_mapper` | `(candidates, carry_over: list[CarryOverFact], changes: list[FactExtractChange]) -> CarryOverIdMapper` |

Union uuid → prompt `id`; collision → `AgentMemValidationError`. Покрывает candidates, `prev_chunk_facts`, `change.uuid`.

#### Post-validation — `validate_fact_classify.py`

```python
def validate_fact_classify_batch(
    items: list[_RemappedFactClassifyItem],
    *,
    changes: list[FactExtractChange],
    id_mapper: CarryOverIdMapper,
    matched_facts: dict[str, CarryOverFact | FactClassifyCandidate],
    known_hashes_in_group: dict[tuple[str, str, str], str],  # (src, tgt, hash) -> fact uuid
    target_entity_uuids: set[str],
) -> tuple[list[ClassifiedFactChange], list[str]]:
```

| Gate | Реализация |
|------|------------|
| `insert` | `id` MUST be null |
| `update` / `unchanged` | `id` MUST resolve в mapper |
| Fact text | non-empty; `len ≥ MIN_FACT_LENGTH` |
| Predicate | `is_screaming_snake_case(predicate.upper())` — reuse `validate.py` |
| Endpoints | `change.source_uuid`, `change.target_uuid ∈ target_entity_uuids` |
| Duplicate insert | reject если `compute_fact_hash(fact)` уже в `(source, target)` group (`known_hashes_in_group`) |
| Orphan `id` | reject + warning |

Remap: `remap_classify_llm_ids(items, id_mapper)` — поле `resolved_uuid`.

#### Target fact set — `target_fact_set.py`

```python
def build_chunk_target_fact_set(
    prev_chunk_facts: list[CarryOverFact],
    changes: list[FactExtractChange],
    classified: list[ClassifiedFactChange],
    *,
    matched_facts: dict[str, CarryOverFact | FactClassifyCandidate],
) -> list[CarryOverFact]:
```

| Случай | Поведение |
|--------|-----------|
| `changes` пуст | return `prev_chunk_facts` |
| Carry-through | facts из `prev`, `uuid ∉ changed_uuids` и `uuid ∉ classified_uuids` |
| `insert` | `CarryOverFact(uuid=uuid4(), fact, predicate, source/target from change)` |
| `update` | patch `{fact, predicate}` на resolved uuid |
| `unchanged` | resolved fact **без patch** — поля из `matched_facts[uuid]` |

Return: carry-through ∪ classified records.

### Оркестрация — `classify_facts.py`

```python
async def classify_facts_from_chunk(
    *,
    session: AsyncSession,
    llm_client: LLMClient,
    embedder_client: EmbedderClient,
    tenant_id: str,
    changes: list[FactExtractChange],
    prev_chunk_facts: list[CarryOverFact],
    target_entities: list[CarryOverEntity],
) -> FactClassifyResult:
```

1. Если `not changes` → `FactClassifyResult(target_facts=prev_chunk_facts)`.
2. Candidate retrieval per change.
3. `id_mapper = build_fact_classify_id_mapper(...)`.
4. `predicates = await list_distinct_predicates(session, tenant_id)`.
5. LLM batch: `complete_json(..., FactClassifyLLMResponse)` — основная `model`, без `max_tokens`.
6. Remap + `validate_fact_classify_batch`.
7. `target_facts = build_chunk_target_fact_set(...)`.
8. Return `FactClassifyResult(...)`.

`_align_classify_response` — по аналогии с entity classify (size mismatch → warnings).

#### Prompt — `prompts/fact_classify.py`

| Константа | Значение |
|-----------|----------|
| `FACT_CLASSIFY_PROMPT_VERSION` | `"v1"` |

Payload per change: `{fact, source_uuid, target_uuid, candidates: [{id, fact, predicate}]}`; soft vocabulary: distinct predicates tenant'а (prefer reuse). Schema field **`id`** only.

#### Persist stub — `persist_chunk.py`

Добавить вход:

```python
classified_facts: list[ClassifiedFactChange],
target_facts: list[CarryOverFact],
```

| `action` | Persist (stub) |
|----------|----------------|
| `insert` / `update` / `unchanged` | `facts=[]` в plan (Step 7); counters 0 |

Wire-only: принять args, не писать `RELATES_TO`.

#### Ingest wiring — `ingest.py`

```python
fact_classify_result = await classify_facts_from_chunk(
    session, llm_client, embedder_client, tenant_id,
    changes=fact_extract_result.changes,
    prev_chunk_facts=prev_chunk_facts,
    target_entities=classify_result.target_entities,
)
warnings.extend(fact_classify_result.warnings)
outcome = await build_chunk_persist_plan(
    ...,
    classified_facts=fact_classify_result.classified,
    target_facts=fact_classify_result.target_facts,
)
prev_chunk_facts = fact_classify_result.target_facts
```

### Дефолты (`config.py`)

| Константа | Значение |
|-----------|----------|
| `FACT_CLASSIFY_PROMPT_VERSION` | `"v1"` |
| `FACT_CANDIDATE_K` | `3` |
| `MIN_FACT_LENGTH` | `10` (reuse) |

---

## Публичный API (`KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | extract entities → classify entities → extract facts → **classify facts** → persist |

Lock / tenant guard — без изменений (I9).

---

## Тестирование

| Слой | Файл(ы) | Маркер |
|------|---------|--------|
| Unit (pure) | `test_fact_classify_validate.py` | — |
| Unit (pure) | `test_target_fact_set.py` | — |
| Unit (pure) | `test_fact_classify_id_mapper.py` | — |
| Unit (replay) | `test_fact_classify_replay.py` | `@pytest.mark.replay` |
| Integration | `test_add_document_*.py` | `@pytest.mark.integration` |

Candidate retrieval: integration smoke (exact + vector path) с seeded facts.

### Record/replay

1. Prompt + schema + `FACT_CLASSIFY_PROMPT_VERSION`.
2. `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_fact_classify_replay.py -m replay`.
3. Обновить multi-chunk integration fixtures (новый LLM call per chunk с non-empty fact changes; embedding fixtures для vector retrieval).

---

## Шаги реализации

- [ ] 1. Models: extend `CarryOverFact`; fact classify DTOs; `__init__.py`; fix existing tests/fixtures
- [ ] 2. Graph: `find_fact_by_hash_in_group`
- [ ] 3. `short_id.build_fact_classify_id_mapper` + unit tests
- [ ] 4. `validate_fact_classify.py` + `target_fact_set.py` + unit tests
- [ ] 5. `config.py`: `FACT_CLASSIFY_PROMPT_VERSION`, `FACT_CANDIDATE_K`
- [ ] 6. `prompts/fact_classify.py` + `classify_facts.py`
- [ ] 7. `persist_chunk.py`: stub args для facts
- [ ] 8. `ingest.py`: classify step; `prev_chunk_facts` из target set
- [ ] 9. Replay tests + fixtures
- [ ] 10. Integration test updates
- [ ] 11. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 7: persist `RELATES_TO`, embeddings batch, fact counters.
- Step 9: candidate retrieval hardening.
- Step 11: `valid_at` / `invalid_at`.
- Step 15: predicate vocabulary cap.
- Step 18: eval-driven anti-hallucination gates.

## Открытые вопросы

Нет.
