# IMPL: Step 13 — Entity summary generation

## Ссылка на спецификацию

[`docs/step-13-entity-summary-generation/feature-spec.md`](./feature-spec.md) — требования и сценарии (часть 2 из 2).

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4 (per-chunk pipeline), §6.6.2 (transactional persist), инварианты I1, I7, I9.

**Предпосылка:** [`implementation-spec-qualifier-pipeline.md`](./implementation-spec-qualifier-pipeline.md) реализована — identity path использует `qualifier`; четыре LLM-этапа extraction/classification не получают `summary`; `ClassifiedEntityChange` содержит `qualifier`, не `summary`.

**Парная спецификация:** spec part 1 покрывает модель и prompts identity path; **эта часть** покрывает генерацию `summary`, parallel execution, post-validation partial accept, persist summary, сценарии консолидации и ошибок.

---

## Модели (`src/agentmem/models/`)

### Новые Pydantic-модели — `models/extraction.py`

```python
class EntitySummaryGenLLMItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    action: Literal["unchanged", "update"]
    summary: str | None = None  # required for update; absent for unchanged


class EntitySummaryGenLLMResponse(BaseModel):
    entities: list[EntitySummaryGenLLMItem] = Field(default_factory=list)


class EntitySummaryChange(BaseModel):
    uuid: str
    action: Literal["unchanged", "update"]
    summary: str | None = None  # set only for update


class EntitySummaryGenResult(BaseModel):
    changes: list[EntitySummaryChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
```

### Изменённые модели

| Модель | Изменение |
|--------|-----------|
| `CarryOverEntity` | после summary gen in-memory `summary` обновляется для `update`; используется в `prev_chunk_entities` |

### Ошибки

Без новых типов исключений.

| Ситуация | Поведение |
|----------|-----------|
| Transport / LLM failure summary gen | propagate; chunk не persist (общая retry policy) |
| Structured response parse failure | то же |
| Partial invalid items в разобранном response | warnings; корректные items применяются |

---

## Pipeline / Search (`src/agentmem/pipeline/`)

### Чистая логика (без I/O)

#### In-memory current summary

Summary generation **не** читает Neo4j. Текущее summary каждой сущности берётся из переданного `target_entities[].summary` — того же in-memory chunk-scoped target set, что формирует spec part 1:

| Источник в target set | `summary` перед summary gen |
|-----------------------|---------------------------|
| carry-over / hint | из `prev_chunk_entities` или search hit |
| classify merge (update/unchanged) | из matched candidate (`Entity.summary` при retrieval) |
| classify insert | `""` |

`current_summaries` для post-validation:

```python
current_summaries = {entity.uuid: entity.summary for entity in target_entities}
```

#### Post-validation — `validate_entity_summary_gen.py` (новый)

```python
def validate_entity_summary_gen_batch(
    items: list[_RemappedSummaryGenItem],
    *,
    id_mapper: CarryOverIdMapper,
    expected_uuids: frozenset[str],
    current_summaries: dict[str, str],
) -> tuple[list[EntitySummaryChange], list[str]]:
```

| Правило | Действие |
|---------|----------|
| Duplicate `id` в batch | все items с этим id → skip + warning |
| Unknown `id` | skip item + warning |
| `unchanged` | `{uuid, action: "unchanged"}`; `summary` MUST be absent |
| `update` | non-empty `summary` после strip; `len(summary) ≤ MAX_ENTITY_SUMMARY_LENGTH` |
| Missing result для expected uuid | warning; сохранить `current_summaries[uuid]` |
| Position/name matching | **запрещено** — только по id |

Невалидный item **не** отменяет обработку соседних корректных items.

#### Apply summary to target set — `apply_entity_summary_changes.py` (новый, inline допустим)

```python
def apply_summary_changes_to_target_entities(
    target_entities: list[CarryOverEntity],
    changes: list[EntitySummaryChange],
) -> list[CarryOverEntity]:
```

Для `update` — заменить `summary` в соответствующей `CarryOverEntity`. Для `unchanged` / missing — оставить текущее значение.

#### Merge summary into persist writes — `persist_chunk.py`

Новая функция или расширение `build_entity_writes_for_classified`:

```python
def build_entity_writes_with_summaries(
    classified: list[ClassifiedEntityChange],
    summary_changes: list[EntitySummaryChange],
    *,
    existing_by_uuid: dict[str, Entity],
) -> tuple[list[EntityWrite], int, int]:
```

| Случай | Write |
|--------|-------|
| classify `insert` + summary `update` | single `create` с `qualifier` + финальным `summary` |
| classify `update` (identity) + summary `update` | один или два merge в один `EntityWrite` |
| classify `unchanged` + summary `update` | `update` только `summary` (+ `updated_at`) |
| summary `unchanged` | summary field не менять |
| summary missing (warning) | сохранить existing / `""` для новой |

Identity fields (`name`, `qualifier`, `entity_type`) — из classify; `summary` — только из summary generation result.

### Оркестрация

| Функция / класс | Этап | Кратко |
|-----------------|------|--------|
| `generate_entity_summaries_from_chunk` | summary gen | LLM + validation |
| `build_entity_summary_gen_messages` | prompt | chunk + target entities с current summary |
| `run_add_document` | ingest | parallel summary gen ∥ fact extract→classify |
| `build_chunk_persist_plan` | persist | принимает `summary_changes` |

#### Summary generation — `generate_entity_summaries.py` (новый)

```python
async def generate_entity_summaries_from_chunk(
    *,
    llm_client: LLMClient,
    chunk_text: str,
    target_entities: list[CarryOverEntity],
) -> EntitySummaryGenResult:
```

Шаги:

1. Построить `current_summaries` из `target_entities` (in-memory, без graph I/O).
2. Построить input list: для каждой entity `{id (short), name, qualifier, entity_type?, summary}` из `target_entities`.
3. LLM `complete_json` → `EntitySummaryGenLLMResponse`.
4. Remap short ids → full uuids.
5. `validate_entity_summary_gen_batch(..., current_summaries=current_summaries)`.
6. Return `EntitySummaryGenResult`.

**UUID для новых сущностей:** id уже назначен на classify (`validate_entity_classify_batch`); summary gen использует тот же short-id mapper. Id означает in-memory entity uuid chunk pipeline, не факт persist в Neo4j.

#### Prompt — `prompts/entity_summary_gen.py` (новый)

| Блок | Содержание |
|------|------------|
| System rules | один результат на входную entity; `unchanged` / `update`; полное standalone summary; консолидация current summary + chunk; не поглощать другие entities списком |
| User | chunk text; JSON array target entities с current summary |
| Soft limit | `ENTITY_SUMMARY_SOFT_LIMIT_TOKENS` — только здесь |

Пример structured output item:

```json
{ "id": "a13f204b", "action": "unchanged" }
```

```json
{ "id": "a13f204b", "action": "update", "summary": "Full consolidated summary..." }
```

Новая сущность с пустым current summary → ожидается `update` с полным summary.

#### Ingest wiring — `ingest.py`

После entity classify, если `target_entities` не пуст:

```python
async def _fact_branch(...):
    fact_extract_result = await extract_facts_from_chunk(...)
    return await classify_facts_from_chunk(...)

summary_task = asyncio.create_task(
    generate_entity_summaries_from_chunk(
        chunk_text=draft.content,
        target_entities=classify_result.target_entities,
        llm_client=llm_client,
    ),
)
fact_classify_result = await _fact_branch(...)
summary_result = await summary_task

target_entities = apply_summary_changes_to_target_entities(
    classify_result.target_entities,
    summary_result.changes,
)
warnings.extend(summary_result.warnings)

outcome = await build_chunk_persist_plan(
    ...,
    classified=classify_result.classified,
    target_entities=target_entities,
    summary_changes=summary_result.changes,
    ...
)
prev_chunk_entities = target_entities
```

Persist начинается **после** обеих веток. Summary generation — pure LLM + validation, без Neo4j session.

Logging:

```python
logger.info(
    "Ingest entity summary gen complete ... changes=%d warnings=%d step_time_ms=...",
    len(summary_result.changes),
    len(summary_result.warnings),
    ...
)
```

Warnings из summary gen → `IngestReport.warnings`.

#### Пустой target entity set

Summary generation **не вызывается** (уже в spec part 1 ingest branch).

### LLM и embeddings (`src/agentmem/clients/`)

| Константа | Значение |
|-----------|----------|
| `ENTITY_SUMMARY_GEN_PROMPT_VERSION` | `"v1"` (новая в `config.py`) |

Embedding batch (`collect_embedding_batch`) — **без изменений** (embed по `canonical_name`, не по summary).

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | +1 LLM call per non-empty chunk target set; `IngestReport.warnings` может содержать summary-gen warnings |

Публичная сигнатура без изменений.

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/test_entity_summary_gen_validate.py` | — | duplicate id; unknown id; missing entity; partial accept; length gate |
| Unit (pure) | `tests/unit/test_apply_entity_summary_changes.py` | — | update/unchanged/missing |
| Unit (pure) | `tests/unit/test_persist_entity_summaries.py` | — | merge classify + summary into EntityWrite |
| Unit (replay) | `tests/unit/test_entity_summary_gen_replay.py` | `@pytest.mark.replay` | neoncorte bio chunk: services not swallowed |
| Integration | `tests/integration/test_add_document_entity_summary.py` | `@pytest.mark.integration` | persisted summary; qualifier unchanged in extract prompt on chunk 2 |
| Integration | `tests/integration/test_add_document_multi_chunk.py` | `@pytest.mark.integration` | summary consolidation across chunks |

### Record/replay

1. Добавить `ENTITY_SUMMARY_GEN_PROMPT_VERSION = "v1"`.
2. Record fixtures для summary gen replay.
3. После изменения summary prompt — bump version + record-missing.
4. E2E regression: первый chunk bio.neoncorte.com — отдельные service/technology entities + non-self-loop facts.

### Покрытие сценариев feature spec

| Сценарий feature spec | Тест |
|-----------------------|------|
| Консолидация S0 + chunk | unit replay + integration multi-chunk |
| Summary unchanged | validate + replay |
| Summary новой сущности | validate insert path |
| Partial invalid response | unit validate |
| Transport error | replay error path / mock LLM failure |
| Parallel с fact extract | ingest integration timing optional; unit mock gather order |
| Следующий chunk: summary не в extract prompt | integration multi-chunk prompt capture |

---

## Шаги реализации

- [ ] 1. Models: `EntitySummaryGen*`, `EntitySummaryChange`, `EntitySummaryGenResult`
- [ ] 2. `config.py`: `ENTITY_SUMMARY_GEN_PROMPT_VERSION = "v1"`
- [ ] 3. Prompt: `prompts/entity_summary_gen.py`
- [ ] 4. `validate_entity_summary_gen.py` + unit tests
- [ ] 5. `generate_entity_summaries_from_chunk` + short-id mapper reuse
- [ ] 6. `apply_summary_changes_to_target_entities`
- [ ] 7. `persist_chunk.py` — merge summary into EntityWrite; убрать interim placeholder из spec part 1
- [ ] 8. `ingest.py` — parallel wiring; logging; warnings
- [ ] 9. Replay tests + record-missing
- [ ] 10. Integration tests (consolidation, partial warnings, bio regression)
- [ ] 11. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Изменение qualifier pipeline (spec part 1).
- Дополнительный graph read перед summary generation (`get_entities_by_uuids` и аналоги).
- Embedding / search / index по summary.
- LLM на read path.
- Document-level summary aggregation.
- Извлечение фактов из сгенерированного summary.

## Открытые вопросы

Нет.
