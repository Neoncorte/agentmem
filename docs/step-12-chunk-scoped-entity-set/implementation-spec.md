# IMPL: Step 12 — Chunk-scoped target entity set

## Ссылка на спецификацию

[`docs/step-12-chunk-scoped-entity-set/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.4 (per-chunk pipeline), §6.4.1 (entity extract), §6.5.1 (structural gates), инварианты I7–I9.

**Предпосылка:** Steps 3–11 реализованы — entity extract с carry-over hint (Step 11), classify entities, fact extract/classify, transactional persist. Сейчас target entity set строится с document-level carry-through (`build_chunk_target_entity_set` + `prev_chunk_entities` в classify); entity extract — delta-only structured output.

---

## Модели (`src/agentmem/models/`)

### Изменённые Pydantic-модели — `models/extraction.py`

| Модель | Изменение |
|--------|-----------|
| `EntityExtractLLMItem` | Structured output с явными `action`; discriminated по полям (см. ниже) |
| `EntityExtractChange` | Добавить `action: Literal["insert", "update", "unchanged"]`; `name` / `summary` опциональны для `update` |
| `EntityExtractResult` | Добавить `carry_over_hint: list[CarryOverEntity]` — снимок hint, использованного на extract (для детерминированного resolve downstream) |

**`EntityExtractLLMItem`** (schema для `complete_json`):

| Поля | `insert` | `unchanged` | `update` |
|------|----------|-------------|----------|
| `id` | отсутствует / `null` | обязателен | обязателен |
| `action` | отсутствует / `null` | `"unchanged"` | `"update"` |
| `name` | обязателен | **запрещён** (post-validation) | опционален |
| `summary` | обязателен | **запрещён** | опционален |

`model_config = ConfigDict(extra="forbid")` — лишние поля → reject на validation.

**`EntityExtractChange`** (после post-validation):

```python
class EntityExtractChange(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    uuid: str | None = None          # обязателен для update / unchanged
    name: str | None = None          # обязателен для insert
    summary: str | None = None       # обязателен для insert
```

Модели classify (`EntityClassifyLLMItem`, `ClassifiedEntityChange`, `EntityClassifyResult`) — **без изменений**.

### Ошибки

Без новых типов. Rejected extract items → `EntityExtractResult.warnings`.

---

## Pipeline / Search (`src/agentmem/pipeline/`)

### Чистая логика (без I/O)

#### Post-validation — `pipeline/validate_entity_extract.py`

Обновить `remap_llm_ids` и `validate_entity_extract_batch` под новую schema.

```python
def validate_entity_extract_batch(
    items: list[_RemappedEntityExtractItem],
    *,
    id_mapper: CarryOverIdMapper,
    carry_over: list[CarryOverEntity],
) -> tuple[list[EntityExtractChange], list[str]]:
```

`carry_over` = объединённый carry-over hint (prev ∪ search), как сегодня на входе extract.

| Gate | Реализация | Warning prefix |
|------|------------|----------------|
| Discriminant | `id is None` и `action is None` → `insert`; `action == "unchanged"` → unchanged; `action == "update"` → update; иначе reject | `invalid action` / `orphan action without id` |
| `insert` | `name` / `summary` strip non-empty; `len(summary) ≤ MAX_ENTITY_EXTRACT_SUMMARY_LENGTH`; `id` MUST be null | empty name/summary, length |
| `unchanged` | `id` resolve в `id_mapper`; `name` / `summary` MUST be absent (после strip — пустые / не заданы) | `unresolved carry-over id`, `unexpected fields on unchanged` |
| `update` | `id` resolve; хотя бы одно из `name` / `summary` non-empty после strip; переданные поля — length gate для `summary` | `update requires name or summary`, length |
| Дубликаты в batch | по `uuid` для unchanged/update; по `normalize_entity_name(name)` для insert | `duplicate` |

**Удалить:** bind carry-over update по normalized name без `id` (бывший path «id absent → match by name»). Hint-entity без `action: unchanged` + `id` → не попадает в output (reject или LLM исправляет на следующем прогоне; gate не создаёт synthetic unchanged).

Normalize name: `normalize_entity_name` из `pipeline/normalize.py`.

Substring I7 gate — по-прежнему не включать (Step 18).

#### Resolve extract → carry-over records — `pipeline/target_entity_set.py`

Новая функция:

```python
def carry_over_hint_by_uuid(
    carry_over_hint: list[CarryOverEntity],
) -> dict[str, CarryOverEntity]:
    ...

def resolve_extract_entities(
    changes: list[EntityExtractChange],
    carry_over_hint: list[CarryOverEntity],
) -> tuple[list[CarryOverEntity], list[ClassifiedEntityChange]]:
```

| `action` | `resolve_extract_entities` |
|----------|----------------------------|
| `unchanged` | `CarryOverEntity` as-is из `carry_over_hint[uuid]`; без `ClassifiedEntityChange` |
| `update` | merge: `name` = `change.name` если задан, иначе hint; `summary` = `change.summary` если задан, иначе hint; `entity_type` из hint; + `ClassifiedEntityChange(action="update", ...)` для persist |
| `insert` | не обрабатывается здесь (→ classify) |

Missing uuid в hint → warning + skip item.

Порядок в `resolved` — порядок batch extract (unchanged/update).

#### Target entity set — переписать `build_chunk_target_entity_set`

```python
def build_chunk_target_entity_set(
    resolved_extract: list[CarryOverEntity],
    classified_inserts: list[ClassifiedEntityChange],
    *,
    matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> list[CarryOverEntity]:
```

| Случай | Поведение |
|--------|-----------|
| `resolved_extract` пуст и `classified_inserts` пуст | return `[]` |
| Classify results | та же логика `classified_records`, что сегодня (insert / update / unchanged из classify) |
| Merge | `resolved_extract` + `classified_records`; dedupe по `uuid` — при конфликте побеждает запись из classify (warning опционально) |

**Удалить:** carry-through из `prev_chunk_entities` (параметр `prev_chunk_entities` и фильтр `carry_through`).

#### Classify ID mapper — `pipeline/short_id.py`

```python
def build_classify_id_mapper(
    candidates: list[EntityClassifyCandidate],
    changes: list[EntityExtractChange],
) -> CarryOverIdMapper:
```

Убрать параметр `carry_over: list[CarryOverEntity]`. Регистрация: candidates + `change.uuid` (для insert всегда `None` — не регистрируется).

### Оркестрация

| Функция / класс | Этап | Изменение |
|-----------------|------|-----------|
| `extract_entities_from_chunk` | extract | новая schema + validation; return `carry_over_hint` в result |
| `resolve_extract_entities` | post-extract | unchanged/update → target + persist updates |
| `classify_entities_from_chunk` | classify | вход **только** `insert` changes; без `prev_chunk_entities` |
| `build_chunk_target_entity_set` | target set | chunk-scoped union |
| `build_entity_extract_messages` | prompt | полный chunk-relevant output, три `action`, wording hint block |
| `run_add_document` | ingest | новый wiring (см. ниже) |
| `build_chunk_persist_plan` | persist | `mention_entity_uuids` из `target_entities`, не только `classified` |

#### `extract_entities_from_chunk` — `pipeline/extract_entities.py`

Без изменений I/O-обвязки (hint search → `build_entity_extract_carry_over_hint` → LLM). Добавить в return:

```python
return EntityExtractResult(
    changes=changes,
    carry_over_hint=carry_over_hint,
    warnings=warnings,
)
```

#### `classify_entities_from_chunk` — `pipeline/classify_entities.py`

```python
async def classify_entities_from_chunk(
    *,
    session: AsyncSession,
    llm_client: LLMClient,
    embedder_client: EmbedderClient,
    tenant_id: str,
    insert_changes: list[EntityExtractChange],
    resolved_extract: list[CarryOverEntity],
    extract_persist_updates: list[ClassifiedEntityChange],
    domain_vocabulary: DomainVocabulary | None = None,
) -> EntityClassifyResult:
```

Альтернатива с меньшим числом параметров: принимать полный `EntityExtractResult` + pre-computed `resolve_extract_entities` output — на усмотрение реализации; публичный контракт ingest — как в таблице feature spec (classify только insert).

| Ветка | Поведение |
|-------|-----------|
| `insert_changes` пуст | skip LLM и candidate retrieval; `classified = extract_persist_updates`; `target_entities = build_chunk_target_entity_set(resolved_extract, [])` |
| иначе | retrieval + LLM только по insert; `classified = extract_persist_updates + classify_batch`; target set merge |

Удалить `_build_matched_entities` dependency на `prev_chunk_entities` — `matched_entities` только из candidates.

Удалить early-return `target_entities=list(prev_chunk_entities)` при пустых changes.

#### Ingest wiring — `pipeline/ingest.py`

Per-chunk loop (фрагмент):

```python
extract_result = await extract_entities_from_chunk(..., prev_chunk_entities=prev_chunk_entities)

resolved_extract, extract_persist_updates = resolve_extract_entities(
    extract_result.changes,
    extract_result.carry_over_hint,
)
insert_changes = [c for c in extract_result.changes if c.action == "insert"]

classify_result = await classify_entities_from_chunk(
    ...,
    insert_changes=insert_changes,
    resolved_extract=resolved_extract,
    extract_persist_updates=extract_persist_updates,
)

fact_extract_result = await extract_facts_from_chunk(
    ...,
    target_entities=classify_result.target_entities,
    chunk_entity_uuids=frozenset(e.uuid for e in classify_result.target_entities),
    ...
)

prev_chunk_entities = classify_result.target_entities  # chunk-scoped; только hint для следующего extract
```

`prev_chunk_entities` **не** передаётся в classify, fact classify, persist.

#### Persist — `pipeline/persist_chunk.py`

Минимальное изменение для корректных `MENTIONS` на unchanged entities:

```python
mention_entity_uuids=[e.uuid for e in target_entities]
```

вместо `mention_entity_uuids_from_classified(classified)`.

Логика alias при canonical rename (`build_entity_writes_for_classified`) — без изменений; extract-resolved `update` попадает в `classified` как `ClassifiedEntityChange(action="update", ...)`.

### LLM и embeddings (`src/agentmem/clients/`)

#### Prompt entity extract — `pipeline/prompts/entity_extract.py`

| Константа | Значение |
|-----------|----------|
| `ENTITY_EXTRACT_PROMPT_VERSION` | `"v4"` (bump в `config.py`) |

Политика prompt (заменить delta-only rules 8–12):

- Carry-over block = entities из **предыдущего chunk target set** ∪ **tenant search hints** (тот же JSON `{id, name, summary}`); user message **не** описывает block как «только previous chunk».
- Output = **полный** chunk-relevant набор: каждая упомянутая в chunk entity — ровно один элемент.
- `unchanged` — `{id, action: "unchanged"}` без `name` / `summary`.
- `update` — `{id, action: "update", ...}` с изменёнными полями; `summary` — **новое полное** описание (замена, не delta); soft limit tokens — как сегодня.
- `insert` — `{name, summary}` без `id`.
- Пустой list допустим только если в chunk нет extractable entities.
- Не включать hint-entities, не упомянутые в chunk.

#### Prompt entity classify — `pipeline/prompts/entity_classify.py`

Без изменений текста и schema (`ENTITY_CLASSIFY_PROMPT_VERSION` не bump).

### Дефолты (`src/agentmem/config.py`)

| Константа | Изменение |
|-----------|-----------|
| `ENTITY_EXTRACT_PROMPT_VERSION` | `"v3"` → `"v4"` |

`ENTITY_EXTRACT_HINT_SEARCH_LIMIT = 10` — без изменений; `search_entities_hybrid` уже cap'ит через `cap_list(..., limit)`.

### Hint search — `pipeline/entity_extract_hint.py`

Без изменений логики merge. Step 12 полагается на существующий limit и dedupe.

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Метод | Изменение |
|-------|-----------|
| `add_document` | Поведение: chunk-scoped target entity set; публичная сигнатура и `IngestReport` без изменений |

Lock / async / tenant guard — без изменений (I9).

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/test_entity_extract_validate.py` | — | gates: insert / unchanged / update; reject extra fields on unchanged; update без summary; reject bind-by-name без id |
| Unit (pure) | `tests/unit/test_resolve_extract_entities.py` | — | **новый** — сценарии unchanged, update name only, update summary replacement, missing hint uuid |
| Unit (pure) | `tests/unit/test_target_entity_set.py` | — | переписать: без carry-through; chunk-scoped union; drop нерелевантного prev entity |
| Unit (pure) | `tests/unit/test_classify_id_mapper.py` | — | убрать cases с `carry_over` param |
| Unit (pure) | `tests/unit/test_entity_extract_hint_merge.py` | — | обновить prompt assertion под новый carry-over wording (если меняется) |
| Unit (replay) | `tests/unit/test_entity_extract_replay.py` | `@pytest.mark.replay` | record-missing после schema/prompt bump |
| Unit (replay) | `tests/unit/test_entity_classify_replay.py` | `@pytest.mark.replay` | classify получает только insert; multi-chunk scenario: North America Ops dropped |
| Unit (replay) | `tests/unit/test_fact_extract_replay.py` | `@pytest.mark.replay` | при необходимости — `chunk_entity_uuids` = все target entities |
| Integration | `tests/integration/test_add_document_multi_chunk.py` | `@pytest.mark.integration` | assert chunk 1 target set без entities, не упомянутых в chunk 1 |
| Integration | ingest corpus | `@pytest.mark.integration` | пересмотреть entity-count assertions при record-missing |

### Record/replay

1. Bump `ENTITY_EXTRACT_PROMPT_VERSION` → `v4`.
2. Локально: `AGENTMEM_FIXTURE_MODE=record-missing uv run pytest tests/unit/test_entity_extract_replay.py tests/unit/test_entity_classify_replay.py -m replay`.
3. Integration multi-chunk: record-missing entity-extract fixtures per chunk.
4. Полный прогон `uv run pytest`; fixture hygiene (`test_zzz_fixture_hygiene`).
5. Commit code + fixtures вместе.

### Regression corpus

Без новых documents. `multi_section_long.md` — основной сценарий drop carry-through (Acme Corp + North America Ops → chunk 1 только упомянутые).

---

## Шаги реализации

- [ ] 1. Models: `EntityExtractLLMItem`, `EntityExtractChange`, `EntityExtractResult.carry_over_hint`; update `models/__init__.py`
- [ ] 2. `config.py`: `ENTITY_EXTRACT_PROMPT_VERSION = "v4"`
- [ ] 3. `validate_entity_extract.py` + unit tests (все gates из feature spec)
- [ ] 4. `resolve_extract_entities` + `build_chunk_target_entity_set` rewrite + unit tests
- [ ] 5. `prompts/entity_extract.py` — новая семантика; bump version
- [ ] 6. `extract_entities.py` — return `carry_over_hint`
- [ ] 7. `classify_entities.py` — insert-only input; убрать `prev_chunk_entities`; новый merge с `resolve_extract_entities`
- [ ] 8. `short_id.py` — `build_classify_id_mapper` без carry_over
- [ ] 9. `ingest.py` — wiring: resolve → classify inserts → chunk-scoped `prev_chunk_entities`; `chunk_entity_uuids`
- [ ] 10. `persist_chunk.py` — `mention_entity_uuids` из `target_entities`
- [ ] 11. Replay tests + `record-missing`; обновить classify/extract replay helpers при необходимости
- [ ] 12. Integration tests (multi-chunk drop scenario)
- [ ] 13. Прогон: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Chunk-scoped fact carry-over; изменение structured output classify и fact extract/classify prompts.
- Candidate retrieval classify (кроме сужения входа до insert).
- Metadata pre-filter hint search; public `search` API.
- Substring-gate I7 на post-validation (Step 18).
- Neo4j schema / graph layer.
- Упрощение fact-extract prompt (удаление блока «Existing entities») — блок станет пустым при chunk-scoped target set; текст prompt не меняем в этой итерации.

## Открытые вопросы

Нет.
