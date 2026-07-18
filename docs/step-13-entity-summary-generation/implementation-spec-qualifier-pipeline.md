# IMPL: Step 13 — Qualifier в pipeline extraction/classification

## Ссылка на спецификацию

[`docs/step-13-entity-summary-generation/feature-spec.md`](./feature-spec.md) — требования и сценарии (часть 1 из 2).

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4 (per-chunk pipeline), инварианты I7–I9.

**Предпосылка:** Steps 3–12 реализованы — chunk-scoped target entity set, entity extract/classify, fact extract/classify, transactional persist. Сейчас identity и enrichment сущности смешаны в поле `summary` на всех четырёх LLM-этапах ingestion.

**Парная спецификация:** [`implementation-spec-summary-generation.md`](./implementation-spec-summary-generation.md) — отдельный этап генерации `summary` и wiring persist. Обе части обязательны для полного покрытия feature spec.

**Покрытие feature spec (эта часть):** поле `qualifier`; entity extract/classify без `summary`; fact extract без `summary`; carry-over/hint без `summary` в четырёх prompts; формирование target entity set по `name` + `qualifier`; пропуск fact-ветки при пустом target set; persist `qualifier` на узле `Entity`. Генерация и persist `summary` — во второй части.

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Entity` | изменён | добавить `qualifier: string` (default `""`) |

`summary` на `Entity` — без изменения семантики persisted поля.

### Индексы и ограничения

Без изменений. Fulltext index по `[canonical_name, aliases, summary]` — как сегодня.

### Миграция схемы

Файл: `src/agentmem/graph/schema.py` (или существующий bootstrap).

- `Entity` создаётся с обязательным свойством `qualifier` при CREATE/MERGE в ingest persist.
- База пересоздаётся; миграция существующих узлов и read-time fallback для отсутствующего свойства **не требуются**.

---

## Модели (`src/agentmem/models/`)

### Изменённые Pydantic-модели

#### `models/entity.py`

| Поле | Изменение |
|------|-----------|
| `Entity.qualifier` | `str = ""` |
| `EntityCreate.qualifier` | `str = ""` |
| `EntityUpdate.qualifier` | `str \| None = None` |

#### `models/extraction.py`

| Модель | Изменение |
|--------|-----------|
| `CarryOverEntity` | добавить `qualifier: str`; `summary` остаётся для in-memory состояния и входа summary-generation (spec part 2), **не** для четырёх LLM prompts |
| `EntityExtractLLMItem` | `summary` → `qualifier: str \| None` |
| `EntityExtractChange` | `summary` → `qualifier: str \| None` |
| `EntityClassifyCandidate` | добавить `qualifier: str`; поле `summary` **сохраняется** для in-memory сборки target set, но **не передаётся** в LLM prompt classify |
| `EntityClassifyLLMItem` | `summary` → `qualifier: str` |
| `ClassifiedEntityChange` | `summary` → `qualifier: str`; поле `summary` **удалить** |

`FactExtract*` / `FactClassify*` — без изменений полей.

### Ошибки

Без новых типов. Rejected items → `warnings` соответствующего этапа.

---

## Graph layer (`src/agentmem/graph/`)

| Метод / структура | Изменение |
|-------------------|-----------|
| `EntityWrite` (`ingest_persist.py`) | добавить `qualifier: str` |
| `create_entity` / `update_entity` (`entities.py`) | read/write `qualifier` |
| `persist_ingest_plan` Cypher MERGE/SET | persist `e.qualifier` на create/update |

### Cypher (фрагмент persist entity)

```cypher
CREATE (e:Entity {
  ...
  qualifier: $qualifier,
  summary: $summary,
  ...
})
```

Update-ветка: `e.qualifier = $qualifier` при identity-update из classify.

---

## Pipeline / Search (`src/agentmem/pipeline/`)

### Чистая логика (без I/O)

#### Post-validation entity extract — `validate_entity_extract.py`

Заменить все gates по `summary` на `qualifier`:

| Gate | Правило |
|------|---------|
| `insert` | `name` и `qualifier` non-empty после strip; **без** programmatic length limit |
| `unchanged` | `name` / `qualifier` MUST be absent |
| `update` | хотя бы одно из `name` / `qualifier` non-empty |
| length | **не проверять** для `qualifier` |

#### Post-validation entity classify — `validate_entity_classify.py`

| Gate | Правило |
|------|---------|
| `qualifier` | non-empty после strip; без programmatic length limit |
| `summary` | **не валидировать** — поле отсутствует в schema |

#### Resolve extract — `target_entity_set.py`

`resolve_extract_entities`:

| `action` | Merge |
|----------|-------|
| `unchanged` | `CarryOverEntity` as-is из hint (`name`, `qualifier`, `summary`, `entity_type`) |
| `update` | merge `name` / `qualifier` из change с hint; `summary` — **только из hint** (graph/carry-over), не из extract |
| `insert` | → classify |

`ClassifiedEntityChange` из extract-update: `qualifier` merged, без `summary`.

#### Target entity set — `build_chunk_target_entity_set` / `_classified_to_carry_over`

| Источник | `qualifier` | `summary` |
|----------|-------------|-----------|
| `resolved_extract` | из resolve | из hint |
| classify `insert` | из classify output | `""` |
| classify `update` | из classify output | из matched candidate / hint |
| classify `unchanged` | из matched | из matched |

`summary` в `CarryOverEntity` — in-memory на всём chunk pipeline; источник для summary generation **без** дополнительного read из Neo4j. В LLM prompts extraction/classification **не передаётся**.

#### Candidate mapping — `classify_entities.py`

`_entity_to_classify_candidate` / `_entity_hit_to_classify_candidate`:

```python
EntityClassifyCandidate(
    uuid=entity.uuid,
    name=entity.canonical_name,
    qualifier=entity.qualifier,
    summary=entity.summary,  # in-memory only; omitted from classify LLM payload
    entity_type=entity.entity_type,
    similarity_score=...,
)
```

Retrieval (`search_entities_hybrid`, embedding query по `name`) — **без изменений**.

### Оркестрация

| Функция / класс | Этап | Изменение |
|-----------------|------|-----------|
| `build_entity_extract_messages` | extract prompt | `qualifier` вместо `summary`; carry-over JSON `{id, name, qualifier}` |
| `build_entity_classify_messages` | classify prompt | changes/candidates: `name`, `qualifier`; без `summary` |
| `build_fact_extract_messages` | fact extract prompt | entity items: `{id, name, qualifier, entity_type?}`; rule 7 — «entity's qualifier» |
| `extract_entities_from_chunk` | extract | без изменений I/O-обвязки |
| `classify_entities_from_chunk` | classify | payload без summary |
| `extract_facts_from_chunk` | fact extract | `_entity_prompt_item` без `summary` |
| `build_entity_writes_for_classified` | persist | писать `qualifier`; `summary` — placeholder до spec part 2 |
| `run_add_document` | ingest | пропуск fact-ветки при пустом target set |

#### Persist entity writes (interim до spec part 2)

`build_entity_writes_for_classified`:

| `action` | Поля write |
|----------|------------|
| `insert` | `canonical_name`, `qualifier`, `entity_type`, `summary=""` |
| `update` | merge `canonical_name` / `qualifier` / `entity_type`; `summary` — сохранить `existing.summary` без изменения |
| `unchanged` | no write |

Полноценный persist `summary` — в [`implementation-spec-summary-generation.md`](./implementation-spec-summary-generation.md).

#### Ingest wiring — `ingest.py`

```python
classify_result = await classify_entities_from_chunk(...)

if not classify_result.target_entities:
    # summary gen и fact extract/classify — skip
    outcome = await build_chunk_persist_plan(
        ...,
        classified=[],
        target_entities=[],
        classified_facts=[],
        target_facts=prev_chunk_facts,  # carry-over facts document-level без изменений
        summary_changes=[],  # spec part 2
    )
else:
    # fact + summary gen — spec part 2 wiring
    ...
```

`prev_chunk_entities = classify_result.target_entities` — carry `{uuid, name, qualifier, summary, entity_type}`; extract prompt использует только `{id, name, qualifier}`.

### LLM и embeddings (`src/agentmem/clients/`)

| Prompt | Файл | `prompt_version` bump |
|--------|------|----------------------|
| Entity extract | `prompts/entity_extract.py` | `ENTITY_EXTRACT_PROMPT_VERSION` → `"v6"` |
| Entity classify | `prompts/entity_classify.py` | `ENTITY_CLASSIFY_PROMPT_VERSION` → `"v4"` |
| Fact extract | `prompts/fact_extract.py` | `FACT_EXTRACT_PROMPT_VERSION` → `"v5"` |
| Fact classify | — | без bump |

**Entity extract prompt — ключевые правила:**

- Rule 8: `qualifier` — одно краткое фактическое предложение; дизамбигуатор, не перечень сервисов/технологий.
- `insert`: `{name, qualifier}` без `id`.
- `update`: `{id, action: "update", name?, qualifier?}`.
- `unchanged`: `{id, action: "unchanged"}`.
- Не запрашивать и не упоминать `summary`.

**Entity classify prompt — ключевые правила:**

- Input/output: `name`, `qualifier`, `entity_type`.
- Удалить rules про consolidate/generate summary.
- Candidates: `{id, name, qualifier, entity_type?, similarity_score}`.

**Fact extract prompt:**

- Entity blocks: `{id, name, qualifier, entity_type?}` — без `summary`.
- Rule 7 self-loop: «already captured in the entity's **qualifier**».

### Дефолты (`src/agentmem/config.py`)

| Константа | Значение |
|-----------|----------|
| `ENTITY_EXTRACT_PROMPT_VERSION` | `"v6"` |
| `ENTITY_CLASSIFY_PROMPT_VERSION` | `"v4"` |
| `FACT_EXTRACT_PROMPT_VERSION` | `"v5"` |

`ENTITY_SUMMARY_SOFT_LIMIT_TOKENS` — **не использовать** в extract/classify prompts (остаётся для summary-generation, spec part 2).

`MAX_ENTITY_SUMMARY_LENGTH` — **не применять** к `qualifier`.

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | Поведение: identity через `qualifier`; публичная сигнатура и `IngestReport` без изменений |

Lock / async / tenant guard — без изменений (I9).

Read/search API возвращает `Entity` с новым полем `qualifier`; search semantics — без изменений.

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/test_entity_extract_validate.py` | — | gates: insert/unchanged/update по `qualifier`; no length limit |
| Unit (pure) | `tests/unit/test_entity_classify_validate.py` | — | classify по `qualifier`; reject empty qualifier |
| Unit (pure) | `tests/unit/test_resolve_extract_entities.py` | — | merge `qualifier`; `summary` preserved from hint |
| Unit (pure) | `tests/unit/test_target_entity_set.py` | — | target set carries `qualifier`; summary internal only |
| Unit (pure) | `tests/unit/test_fact_extract_prompt.py` (или аналог) | — | entity payload без `summary` |
| Unit (replay) | `tests/unit/test_entity_extract_replay.py` | `@pytest.mark.replay` | record-missing после prompt bump |
| Unit (replay) | `tests/unit/test_entity_classify_replay.py` | `@pytest.mark.replay` | candidates/changes без summary |
| Unit (replay) | `tests/unit/test_fact_extract_replay.py` | `@pytest.mark.replay` | entity blocks без summary |
| Integration | `tests/integration/test_add_document_*.py` | `@pytest.mark.integration` | persisted `Entity.qualifier`; empty target set skips facts |

### Record/replay

1. Bump `ENTITY_EXTRACT_PROMPT_VERSION`, `ENTITY_CLASSIFY_PROMPT_VERSION`, `FACT_EXTRACT_PROMPT_VERSION`.
2. `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_entity_extract_replay.py tests/unit/test_entity_classify_replay.py tests/unit/test_fact_extract_replay.py -m replay`.
3. Полный прогон `uv run pytest`; fixture hygiene.

---

## Шаги реализации

- [ ] 1. Models: `Entity`, `CarryOverEntity`, extraction DTOs — `summary` → `qualifier` на identity path
- [ ] 2. Graph: `EntityWrite`, Cypher persist, `entities.py` read/write `qualifier`
- [ ] 3. `validate_entity_extract.py` + unit tests
- [ ] 4. `validate_entity_classify.py` + unit tests
- [ ] 5. `target_entity_set.py` — merge `qualifier`; preserve `summary` from hint only
- [ ] 6. Prompts: entity extract, entity classify, fact extract + config version bumps
- [ ] 7. `classify_entities.py` — candidate mapping с `qualifier`
- [ ] 8. `prompts/fact_extract.py` — `_entity_prompt_item` без summary
- [ ] 9. `persist_chunk.py` — interim entity writes с `qualifier`, summary placeholder
- [ ] 10. `ingest.py` — skip fact branch при пустом target set; carry-over hint без summary в extract
- [ ] 11. Replay tests + record-missing
- [ ] 12. Integration: persisted qualifier; empty-chunk no facts
- [ ] 13. **Следующий шаг:** [`implementation-spec-summary-generation.md`](./implementation-spec-summary-generation.md)

---

## Вне scope

- Новый LLM-этап summary generation и parallel wiring.
- Полноценный persist `summary` (кроме interim placeholder).
- Изменение embedding, fulltext index, hybrid search, candidate retrieval mechanics.
- Fact classify prompt/schema.
- Миграция существующих данных (база пересоздаётся).

## Открытые вопросы

Нет.
