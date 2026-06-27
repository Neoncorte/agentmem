# IMPL: Step 3 — Pipeline step 1: extract entities

## Ссылка на спецификацию

[`docs/entity-extract/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4 (per-chunk pipeline, short ID mapper), §6.4.1 (extract entities), §6.5.1 (structural gates step 1), инварианты I7–I9.

**Предпосылка:** Phase 0, Phase 1 ingestion MVP и Step 2 full chunking реализованы (`run_add_document` — multi-chunk loop, combined `extract_from_chunk` + `build_chunk_persist_plan`).

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Document` / `Chunk` / `Entity` / `Fact` / связи | **без изменений** | Шаг не пишет в граф; persist — interim stub через существующий `ingest_persist` |

### Индексы и ограничения

Без изменений.

### Миграция схемы

Без изменений.

---

## Модели (`src/agentmem/models/`)

### Новые / изменённые Pydantic-модели

**Удалить** (Phase 1 combined extract only):

| Модель | Причина |
|--------|---------|
| `ExtractionResult` | combined path |
| `ExtractedEntity` | combined path (`entity_type`, `mentions`) |

**Сохранить** до Step 5 (fact validation unit tests, будущий extract facts):

| Модель | Файл |
|--------|------|
| `ExtractedFact` | `models/extraction.py` |

**Новые** — `models/extraction.py` (или `models/entity_extract.py`):

| Модель | Поля | Назначение |
|--------|------|------------|
| `CarryOverEntity` | `uuid: str`, `name: str`, `summary: str` | In-memory carry-over между chunks; full uuid в pipeline |
| `EntityExtractLLMItem` | `name: str`, `summary: str`, `id: str \| None = None` | Structured output schema для LLM (`id` — optional carry-over reference) |
| `EntityExtractLLMResponse` | `entities: list[EntityExtractLLMItem]` | Root schema для `complete_json` |
| `EntityExtractChange` | `name: str`, `summary: str`, `uuid: str \| None = None` | Validated change после post-validation; `uuid` set для update carry-over |
| `EntityExtractResult` | `changes: list[EntityExtractChange]`, `warnings: list[str]` | Выход `extract_entities_from_chunk` |

Обновить `models/__init__.py`: экспорт новых моделей; убрать `ExtractionResult`, `ExtractedEntity`.

### Ошибки

Без новых типов. Rejected элементы → `EntityExtractResult.warnings`; hard failure LLM — проброс исключения клиента (как Phase 1).

---

## Graph layer (`src/agentmem/graph/`)

Без новых методов и Cypher. Шаг не обращается к Neo4j.

Interim persist reuse Phase 1 graph methods через `build_chunk_persist_plan` → `ingest_persist` (exact entity dedup, `MENTIONS`).

---

## Pipeline / Search (`src/agentmem/pipeline/`)

### Чистая логика (без I/O)

#### Short ID mapper — `pipeline/short_id.py`

| Функция | Сигнатура | Правило |
|---------|-----------|---------|
| `prompt_id_from_uuid` | `(uuid: str) -> str` | Первая секция до первого `-` |
| `build_carry_over_id_mapper` | `(entities: list[CarryOverEntity]) -> CarryOverIdMapper` | `id_to_uuid`, `uuid_to_id`; collision двух carry-over на один `id` → `AgentMemValidationError` (не должно случиться при валидных uuid v4) |

`CarryOverIdMapper` — `@dataclass(frozen=True)` с методами `to_prompt_id(uuid)`, `resolve_id(id) -> str | None`.

#### Post-validation — `pipeline/validate_entity_extract.py`

```python
def validate_entity_extract_batch(
    items: list[EntityExtractLLMItem],
    *,
    id_mapper: CarryOverIdMapper,
    carry_over: list[CarryOverEntity],
) -> tuple[list[EntityExtractChange], list[str]]:
```

Порядок обработки batch: sequential; duplicate normalized name tracking in-batch.

| Gate | Реализация | Warning prefix |
|------|------------|----------------|
| Name | `name.strip()` non-empty | `Entity {name!r} rejected: empty name` |
| Summary | strip non-empty; `len ≤ MAX_ENTITY_SUMMARY_LENGTH` (300) | empty / length |
| Carry-over id | если `id` в item после remap — MUST resolve в `id_mapper` | `unresolved carry-over id {id!r}` |
| Дубликаты в batch | `normalize_entity_name`; первая wins | `duplicate normalized name {name!r}` |
| Carry-over по name | `id` absent → ровно одна carry-over entity с тем же normalized name → update, bind `uuid` | если >1 match → reject |
| Новая entity | `id` present, но name не совпадает с mapped carry-over → reject orphan id path уже покрывает | — |

**Remap до validation:** helper `remap_llm_ids(items, id_mapper) -> list[EntityExtractLLMItem]` заменяет optional `id` на internal поле или промежуточную структуру с `carry_over_uuid: str | None`. Проще: после LLM парсинга пройти items и для каждого с `id` установить `carry_over_uuid = id_mapper.resolve_id(id)`; если `id` задан и resolve failed — элемент идёт в validation с orphan id (reject).

Normalize name: существующий `normalize_entity_name` из `pipeline/normalize.py`.

**Не включать:** substring I7 gate (Step 18).

#### Carry-over merge (stub target set) — `pipeline/carry_over.py`

```python
def build_next_carry_over(
    prev: list[CarryOverEntity],
    changes: list[EntityExtractChange],
    persisted_entities: list[CarryOverEntity],
) -> list[CarryOverEntity]:
```

Алгоритм:

1. `changed_uuids` = `{c.uuid for c in changes if c.uuid}`.
2. `changed_new_names` = `{normalize_entity_name(c.name) for c in changes if not c.uuid}`.
3. `unchanged` = entries из `prev`, чей `uuid ∉ changed_uuids` и `normalize(name) ∉ changed_new_names`.
4. Return `unchanged + persisted_entities`.

`persisted_entities` строит `build_chunk_persist_plan` / ingest из успешно записанных entity changes (uuid, canonical name, summary после write).

### Оркестрация

| Функция / класс | Этап | Кратко |
|-----------------|------|--------|
| `extract_entities_from_chunk` | extract (step 1) | LLM + remap + post-validation |
| `build_entity_extract_messages` | prompt | carry-over `{id, name, summary}` + chunk_text |
| `validate_entity_extract_batch` | validate | structural gates §6.5.1 step 1 |
| `build_next_carry_over` | ingest state | stub target entity set между chunks |
| `build_chunk_persist_plan` | persist (interim) | только entity changes; facts path отключён |
| `run_add_document` | ingest | entity extract вместо combined extract |

#### `extract_entities_from_chunk` — `pipeline/extract_entities.py`

```python
async def extract_entities_from_chunk(
    *,
    llm_client: LLMClient,
    chunk_text: str,
    prev_chunk_entities: list[CarryOverEntity],
) -> EntityExtractResult:
```

1. `id_mapper = build_carry_over_id_mapper(prev_chunk_entities)`.
2. `messages = build_entity_extract_messages(chunk_text, prev_chunk_entities, id_mapper)`.
3. `response = await llm_client.complete_json(messages, EntityExtractLLMResponse, max_tokens=ENTITY_EXTRACT_MAX_TOKENS)`.
4. Remap optional `id` → `carry_over_uuid` на каждом item (internal).
5. `changes, warnings = validate_entity_extract_batch(...)`.
6. Return `EntityExtractResult(changes=changes, warnings=warnings)`.

**Не передавать:** `reference_time`, `existing_predicates`, текст других chunks.

#### Prompt — `pipeline/prompts/entity_extract.py`

| Константа | Значение |
|-----------|----------|
| `ENTITY_EXTRACT_PROMPT_VERSION` | `"v1"` (в `config.py`, import в prompt module) |

Перенести и адаптировать из Phase 1 `_ENTITY_EXCLUSIONS` + entity rules (без `entity_type`, `mentions`, facts, predicates, datetime).

Prompt policy (feature spec):

- Только `chunk_text` + carry-over block (JSON или bullet list `{id, name, summary}`).
- Output — **только изменения** относительно carry-over; unchanged не включать.
- Summary: 1–3 предложения; soft limit **`~200` chars** в prompt (`ENTITY_EXTRACT_SUMMARY_SOFT_LIMIT`).
- Hard gate post-validation: `MAX_ENTITY_SUMMARY_LENGTH = 300`.
- No world knowledge; carry-over только для updates.

System message: роль extract entities для knowledge graph; user message: carry-over section + chunk delimiters.

#### Ingest wiring — `pipeline/ingest.py`

Per-chunk loop (после `build_chunk_drafts`):

```python
prev_chunk_entities: list[CarryOverEntity] = []

for draft in chunk_drafts:
    extract_result = await extract_entities_from_chunk(
        llm_client=llm_client,
        chunk_text=draft.content,
        prev_chunk_entities=prev_chunk_entities,
    )
    outcome = await build_chunk_persist_plan(
        ...,
        entity_changes=extract_result.changes,
        embedder_client=embedder_client,
    )
    prev_chunk_entities = build_next_carry_over(
        prev_chunk_entities,
        extract_result.changes,
        outcome.persisted_carry_over,  # new field on ChunkPersistOutcome
    )
    warnings.extend(extract_result.warnings)
    warnings.extend(outcome.warnings)
```

**Удалить из ingest loop:**

- `extract_from_chunk`
- `graph_facts.list_distinct_predicates` (до Step 5)
- передачу `ExtractionResult` в persist

**IngestReport counters (Step 3):** `facts_created = 0`, `facts_merged = 0`, `facts_rejected = 0` всегда (facts — Step 5).

Lock / tenant guard — без изменений (I9).

#### Interim persist stub — `pipeline/persist_chunk.py`

Сигнатура: заменить `extraction: ExtractionResult` на `entity_changes: list[EntityExtractChange]`.

| Поведение | Правило |
|-----------|---------|
| Validation | entity changes уже validated в extract step; persist не re-validates summary gates |
| Insert (no `uuid`) | Phase 1 exact dedup by normalized name; create или merge aliases |
| Update (`uuid` set) | Lookup by uuid; update `summary` и `canonical_name` если изменились; merge aliases при alias name |
| Facts | **не обрабатывать** — пустой `fact_writes` |
| `ChunkPersistOutcome` | добавить `persisted_carry_over: list[CarryOverEntity]` для merge |

Stub не присваивает `entity_type` (остаётся `None` или existing на merge).

**Удалить файлы:**

| Файл | Причина |
|------|---------|
| `pipeline/extract.py` | combined extract |
| `pipeline/prompts/extraction.py` | combined prompt |

**Оставить** `pipeline/validate.py`: `validate_extracted_fact`, `endpoint_in_fact`, predicate gates — для Step 5 unit tests. Удалить `validate_extracted_entity` (заменён `validate_entity_extract_batch`).

### LLM и embeddings (`src/agentmem/clients/`)

Без изменений протокола. Использовать `llm_client.complete_json` с основной `model` (не `small_llm_model`).

Record/replay fingerprint включает `ENTITY_EXTRACT_PROMPT_VERSION` через messages content (как chunk split).

### Дефолты (`src/agentmem/config.py`)

| Константа | Значение | Назначение |
|-----------|----------|------------|
| `MAX_ENTITY_SUMMARY_LENGTH` | `300` | hard gate (уже есть) |
| `ENTITY_EXTRACT_SUMMARY_SOFT_LIMIT` | `200` | текст prompt |
| `ENTITY_EXTRACT_MAX_TOKENS` | `2048` | structured list entities only |
| `ENTITY_EXTRACT_PROMPT_VERSION` | `"v1"` | bump при изменении prompt/schema |

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | поведение: entities persist через entity extract; facts не извлекаются до Step 5 |

Публичная сигнатура и `IngestReport` — без изменений полей; fact counters = 0 на Step 3.

Lock / async — без изменений.

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/test_short_id_mapper.py` | — | `prompt_id_from_uuid`, mapper resolve |
| Unit (pure) | `tests/unit/test_entity_extract_validate.py` | — | все reject/accept сценарии из feature spec (duplicate name, orphan id, empty name/summary, length 301, carry-over by name) |
| Unit (pure) | `tests/unit/test_carry_over_merge.py` | — | unchanged + update + new entity merge |
| Unit (replay) | `tests/unit/test_entity_extract_replay.py` | `@pytest.mark.replay` | `company_info`, `neoncorte_about` — entities only |
| Unit (pure) | `tests/unit/test_extraction_validate.py` | — | **удалить** entity tests; оставить только fact-related если есть |
| Unit (replay) | `tests/unit/test_extraction_replay.py` | — | **удалить** |
| Integration | `tests/integration/test_add_document_ingest.py` | `@pytest.mark.integration` | убрать `facts_created >= 1`; entities + MENTIONS |
| Integration | `tests/integration/test_add_document_fact_dedup.py` | — | **удалить** (facts — Step 5) |
| Integration | `tests/integration/test_add_document_multi_chunk.py` | `@pytest.mark.integration` | без изменений entity assertions; record-missing новых entity-extract fixtures per chunk |
| Integration | остальные ingest/integration | `@pytest.mark.integration` | убрать assertions на facts там, где ingest больше не создаёт facts |

### Record/replay

1. Реализовать prompt + schema.
2. Локально: `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_entity_extract_replay.py -m replay`.
3. Record integration multi-chunk fixtures для entity-extract calls (отдельные fingerprint от combined extract).
4. **Удалить** LLM fixtures, привязанные только к combined extraction prompt (fingerprint mismatch после удаления prompt).
5. Commit code + fixtures вместе.

Replay test asserts:

- structured parse → non-empty entities для `company_info` (без facts).
- carry-over replay case: unit test с synthetic `prev_chunk_entities` + fixed chunk fixture (optional second fixture file).

### Regression corpus

Без расширения корпуса (Step 10). Существующие documents (`company_info.json`, `neoncorte_about.md`, `multi_section_long.md`) — достаточны для Step 3.

---

## Шаги реализации

- [ ] 1. `config.py`: `ENTITY_EXTRACT_*` constants
- [ ] 2. Models: `CarryOverEntity`, `EntityExtractLLM*`, `EntityExtractChange`, `EntityExtractResult`; удалить `ExtractionResult`, `ExtractedEntity`; update `__init__.py`
- [ ] 3. `pipeline/short_id.py` + unit tests
- [ ] 4. `pipeline/prompts/entity_extract.py` + `ENTITY_EXTRACT_PROMPT_VERSION`
- [ ] 5. `pipeline/validate_entity_extract.py` + unit tests (feature spec scenarios)
- [ ] 6. `pipeline/extract_entities.py`
- [ ] 7. `pipeline/carry_over.py` + unit tests
- [ ] 8. Refactor `persist_chunk.py`: `entity_changes`, stub update summary, `persisted_carry_over`, no facts
- [ ] 9. Refactor `ingest.py`: entity extract loop, carry-over state; remove combined extract + predicates fetch
- [ ] 10. Delete `extract.py`, `prompts/extraction.py`; trim `validate.py`
- [ ] 11. Replay tests + `record-missing`; delete old combined fixtures/tests
- [ ] 12. Update integration tests (no facts assertions)
- [ ] 13. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 4: classify entities (candidate retrieval, `insert` | `update` | `unchanged`, `entity_type`, algorithmic target set).
- Step 5–6: extract/classify facts; persist facts; integration assertions на `RELATES_TO`.
- Step 7: single transaction persist refactor; полный carry-over contract с classify.
- Algorithmic I7 gates (substring name/summary в chunk) — Step 18.
- `reference_time`, predicates tenant'а в entity extract prompt.
- Neo4j schema / graph layer changes.

## Открытые вопросы

Нет.
