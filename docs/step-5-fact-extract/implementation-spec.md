# IMPL: Step 5 — Pipeline step 3: extract facts

## Ссылка на спецификацию

[`docs/step-5-fact-extract/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4.3 (extract facts), §6.5.1 (step 3 gates), инварианты I3, I7, I8, I9.

**Предпосылка:** Step 3–4 реализованы (`extract_entities_from_chunk`, `classify_entities_from_chunk`, target entity set carry-over через `classify_result.target_entities`).

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Entity` / `Fact` / `RELATES_TO` / остальное | **без изменений** | Step 5 — без read/write; persist facts — Step 7 |

### Индексы и ограничения

Без изменений.

### Миграция схемы

Без изменений.

---

## Модели (`src/agentmem/models/`)

### Новые / изменённые Pydantic-модели

**Удалить** (Phase 1 combined extract):

| Модель | Причина |
|--------|---------|
| `ExtractedFact` | заменяется per-chunk fact extract без `predicate` |

**Новые** — `models/extraction.py` (или `models/fact_extract.py`):

| Модель | Поля | Назначение |
|--------|------|------------|
| `CarryOverFact` | `uuid: str`, `fact: str`, `source_uuid: str`, `target_uuid: str` | In-memory target fact set предыдущего chunk (Step 6); full uuid в pipeline |
| `FactExtractLLMItem` | `fact: str`, `source: str`, `target: str`, `id: str \| None = None` | Structured output schema; `source`/`target` — short `id` или name entity |
| `FactExtractLLMResponse` | `facts: list[FactExtractLLMItem]` | Root для `complete_json` |
| `FactExtractChange` | `fact: str`, `source_uuid: str`, `target_uuid: str`, `uuid: str \| None = None` | После post-validation; `uuid` set для update carry-over fact |
| `FactExtractResult` | `changes: list[FactExtractChange]`, `warnings: list[str]` | Выход `extract_facts_from_chunk` |

Обновить `models/__init__.py`: экспорт новых моделей; убрать `ExtractedFact`.

### Ошибки

Без новых типов. Rejected items → `FactExtractResult.warnings`. Collision short `id` в mapper → `AgentMemValidationError` (как entity extract).

---

## Graph layer (`src/agentmem/graph/`)

Без новых методов и Cypher. Шаг не обращается к Neo4j.

---

## Pipeline / Search (`src/agentmem/pipeline/`)

### Чистая логика (без I/O)

#### ID mapper — расширить `pipeline/short_id.py`

| Функция | Сигнатура | Правило |
|---------|-----------|---------|
| `build_entity_id_mapper` | `(target_entities: list[CarryOverEntity]) -> CarryOverIdMapper` | Alias/reuse `build_carry_over_id_mapper(target_entities)` — все entities target set Step 4 |
| `build_fact_carry_over_id_mapper` | `(facts: list[CarryOverFact]) -> CarryOverIdMapper` | Union fact uuid → prompt `id`; collision → `AgentMemValidationError` |

Entity mapper покрывает endpoints; fact mapper — только carry-over fact `id` для updates.

#### Endpoint resolve — `pipeline/validate_fact_extract.py`

```python
def resolve_entity_endpoint(
    ref: str,
    *,
    entity_id_mapper: CarryOverIdMapper,
    target_entities: list[CarryOverEntity],
) -> str | None:
```

| Шаг | Правило |
|-----|---------|
| 1 | `entity_id_mapper.resolve_id(ref.strip())` — если ref совпал с short `id` |
| 2 | Иначе `normalize_entity_name(ref)` → ровно одна entity в `target_entities` с тем же normalized name → её `uuid` |
| 3 | 0 или >1 name match → `None` |

#### Post-validation — `pipeline/validate_fact_extract.py`

```python
@dataclass(frozen=True)
class _RemappedFactExtractItem:
    fact: str
    source_ref: str
    target_ref: str
    llm_id: str | None
    carry_over_uuid: str | None
    source_uuid: str | None
    target_uuid: str | None


def remap_fact_llm_ids(
    items: list[FactExtractLLMItem],
    *,
    fact_id_mapper: CarryOverIdMapper,
    entity_id_mapper: CarryOverIdMapper,
    target_entities: list[CarryOverEntity],
) -> list[_RemappedFactExtractItem]: ...


def validate_fact_extract_batch(
    items: list[_RemappedFactExtractItem],
    *,
    fact_id_mapper: CarryOverIdMapper,
) -> tuple[list[FactExtractChange], list[str]]:
```

`remap_fact_llm_ids` выполняется **до** validation: fact `id` → `carry_over_uuid`; `source`/`target` → `source_uuid`/`target_uuid` через `resolve_entity_endpoint`.

| Gate | Реализация | Warning prefix |
|------|------------|----------------|
| Fact text | `fact.strip()` non-empty | `Fact rejected: empty fact text` |
| Min length | `len(fact.strip()) ≥ MIN_FACT_LENGTH` (10) | `fact text too short (min 10 chars)` |
| Endpoints exist | `source_uuid` и `target_uuid` resolved | `unresolved source` / `unresolved target` |
| Carry-over fact id | если `llm_id` задан — MUST resolve в `fact_id_mapper` | `unresolved carry-over fact id {id!r}` |
| Дубликаты в batch | ключ `(source_uuid, target_uuid, normalize_entity_name(fact))`; первая wins | `duplicate fact in batch` |

Duplicate key использует `normalize_entity_name` на fact text (тот же normalize, что в `compute_fact_hash`; hash на Step 5 **не** вычисляется).

**Не включать:** predicate format; `endpoint_in_fact` / fuzzy token match (I2); evidence / verbatim ⊆ chunk (Step 18); algorithmic I7 substring gate.

Unary facts (`source_uuid == target_uuid`) — допустимы после resolve (I3).

#### Phase 1 cleanup — `pipeline/validate.py`

| Элемент | Действие |
|---------|----------|
| `validate_extracted_fact` | **удалить** |
| `endpoint_in_fact`, `is_screaming_snake_case` | **оставить** — Step 6 / Step 18 reuse |

### Оркестрация

| Функция | Этап | Кратко |
|---------|------|--------|
| `extract_facts_from_chunk` | extract (step 3) | LLM + remap + post-validation |
| `build_fact_extract_messages` | prompt | carry-over facts + target entities + chunk_text |
| `validate_fact_extract_batch` | validate | structural gates §6.5.1 step 3 |

#### `extract_facts_from_chunk` — `pipeline/extract_facts.py`

```python
async def extract_facts_from_chunk(
    *,
    llm_client: LLMClient,
    chunk_text: str,
    target_entities: list[CarryOverEntity],
    prev_chunk_facts: list[CarryOverFact],
) -> FactExtractResult:
```

1. `entity_id_mapper = build_entity_id_mapper(target_entities)`.
2. `fact_id_mapper = build_fact_carry_over_id_mapper(prev_chunk_facts)`.
3. `messages = build_fact_extract_messages(chunk_text, target_entities, prev_chunk_facts, entity_id_mapper, fact_id_mapper)`.
4. `response = await llm_client.complete_json(messages, FactExtractLLMResponse)` — без `max_tokens`.
5. `remapped = remap_fact_llm_ids(response.facts, fact_id_mapper=..., entity_id_mapper=..., target_entities=...)`.
6. `changes, warnings = validate_fact_extract_batch(remapped, fact_id_mapper=fact_id_mapper)`.
7. Return `FactExtractResult(changes=changes, warnings=warnings)`.

**Не передавать:** `reference_time` (Step 11), predicates tenant'а, текст других chunks, graph fact set.

#### Prompt — `pipeline/prompts/fact_extract.py`

| Константа | Значение |
|-----------|----------|
| `FACT_EXTRACT_PROMPT_VERSION` | `"v1"` (в `config.py`) |

Payload:

| Блок | Формат в prompt |
|------|-----------------|
| Target entities | `{id, name, summary}` — full target set Step 4; `entity_type` **не** передаётся |
| Carry-over facts | `{id, fact, source, target}` — `source`/`target` как short entity `id` или name |
| Chunk | delimited `chunk_text` |

Prompt policy (feature spec):

- Новые facts — только из текста текущего chunk; no world knowledge.
- Carry-over — только для updates существующих facts, обоснованных текстом chunk.
- `fact` — natural language, self-contained, ~1 предложение; без filler.
- Prefer full entity names из target set.
- Unary: `source == target` (scalar attributes).
- Output — **только изменения** относительно carry-over; unchanged carry-over **не** включать.
- Пустой список — валидный output.

Schema field **`id`** only для carry-over fact updates (не `short_id`, не `match_uuid`, не full uuid).

#### Ingest wiring — `pipeline/ingest.py`

Per-chunk loop — **после** entity classify, **до** persist (Step 6 classify — отдельный вызов позже):

```python
prev_chunk_facts: list[CarryOverFact] = []

for draft in chunk_drafts:
    extract_result = await extract_entities_from_chunk(...)
    classify_result = await classify_entities_from_chunk(...)

    fact_extract_result = await extract_facts_from_chunk(
        llm_client=llm_client,
        chunk_text=draft.content,
        target_entities=classify_result.target_entities,
        prev_chunk_facts=prev_chunk_facts,
    )
    warnings.extend(fact_extract_result.warnings)

    outcome = await build_chunk_persist_plan(...)  # без изменений на Step 5
    ...
    # prev_chunk_facts обновляется в Step 6 (target fact set); до Step 6 — остаётся []
```

`fact_extract_result.changes` пока **не** передаётся в persist (Step 7). Wire-only: вызов + warnings в `IngestReport`.

Counters `facts_created` / `facts_merged` / `facts_rejected` — без изменений (0 / stub до Step 7).

### LLM и embeddings

Протокол без изменений. Основная `model` LLM-клиента (не `small_llm_model`). Embedder на Step 5 **не** используется.

### Дефолты (`src/agentmem/config.py`)

| Константа | Значение | Назначение |
|-----------|----------|------------|
| `MIN_FACT_LENGTH` | `10` | hard gate (уже есть) |
| `FACT_EXTRACT_PROMPT_VERSION` | `"v1"` | bump при изменении prompt/schema |

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | ingest: extract entities → classify entities → **extract facts** → persist (entities only) |

Сигнатура / `IngestReport` — без новых полей. Lock / tenant guard — без изменений (I9).

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures |
|------|---------|--------|----------|
| Unit (pure) | `tests/unit/test_fact_extract_validate.py` | — | все reject/accept сценарии feature spec |
| Unit (pure) | `tests/unit/test_fact_id_mapper.py` | — | entity + fact mapper collision |
| Unit (replay) | `tests/unit/test_fact_extract_replay.py` | `@pytest.mark.replay` | fixed chunk + target entities + carry-over |
| Integration | `tests/integration/test_add_document_*.py` | `@pytest.mark.integration` | wire extract в ingest; без assertions на `RELATES_TO` / fact counters |

### Unit-тесты validation (pure)

Покрыть сценарии feature spec:

- первый chunk — binary facts, без fact `id`;
- unary self-loop;
- carry-over unchanged → LLM `[]` → empty changes, no warnings;
- update carry-over с `id` → `uuid` в output;
- endpoints по name и по entity `id`;
- reject: short fact, empty fact, unresolved endpoint, orphan fact id, duplicate batch;
- ambiguous entity name (2 entities с одним normalized name) → reject endpoint.

Carry-over facts в unit — **фикстурные** `CarryOverFact` (Step 6 stub).

### Record/replay

1. Prompt + schema + `FACT_EXTRACT_PROMPT_VERSION`.
2. `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_fact_extract_replay.py -m replay`.
3. Replay corpus: минимум `company_info.json`, `neoncorte_about.md`, multi-chunk doc с carry-over facts (chunk index ≥ 1).

### Cleanup тестов Phase 1

| Файл | Действие |
|------|----------|
| `tests/unit/test_extraction_validate.py` | удалить или заменить: predicate/Phase 1 gates → Step 6; перенести `endpoint_in_fact` / `is_screaming_snake_case` в отдельный файл при необходимости |

---

## Шаги реализации

- [ ] 1. **Cleanup Phase 1:** удалить `ExtractedFact`, `validate_extracted_fact`; обновить `test_extraction_validate.py`
- [ ] 2. `config.py`: добавить `FACT_EXTRACT_PROMPT_VERSION`
- [ ] 3. Models: `CarryOverFact`, fact extract DTOs; `__init__.py`
- [ ] 4. `short_id.py`: `build_entity_id_mapper`, `build_fact_carry_over_id_mapper` + unit tests
- [ ] 5. `validate_fact_extract.py`: `resolve_entity_endpoint`, remap, batch validation + unit tests
- [ ] 6. `prompts/fact_extract.py` + `extract_facts.py`
- [ ] 7. `ingest.py`: wire `extract_facts_from_chunk`; `prev_chunk_facts = []` до Step 6
- [ ] 8. Replay tests + fixtures (`record-missing`)
- [ ] 9. Integration: smoke ingest с fact extract в loop (без fact persist assertions)
- [ ] 10. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 6: classify facts — candidate retrieval, `insert` | `update` | `unchanged`, `predicate`, target fact set, обновление `prev_chunk_facts`.
- Step 7: persist `RELATES_TO`, embeddings batch, fact counters.
- Step 11: `reference_time`, `valid_at` / `invalid_at`.
- Step 18: evidence quotes, verbatim ⊆ chunk, `endpoint_in_fact` gate.
- `fact_hash` computation на extract path.
- Predicates tenant'а в prompt.

## Открытые вопросы

Нет.
