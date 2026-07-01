# IMPL: Step 8 — Search: FTS + hybrid baseline

## Ссылка на спецификацию

[`docs/step-8-search/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.6.1, §7.1–§7.3, §7.7, §8.2–§8.3, инварианты I8; read path без LLM (§2.4).

**Предпосылка:** Steps 0–7 реализованы. Phase 1 search: vector-only entities/facts, FTS chunks, `filters` игнорируются, materialize отсутствует; classify entity retrieval — vector-only после exact short-circuit.

---

## Граф (Neo4j)

### Индексы

Без изменений в Step 8 — reuse `chunk_content`, `entity_search`, `fact_search`, vector indexes из Step 0. Pre-filter по `reference_time` — predicate на `Document.reference_time` (existing property); composite `(tenant_id, reference_time)` — optional follow-up при профилировании.

### Persist `RELATES_TO`

Убрать запись temporal-полей на ребро до Step 15:

| Операция | Убрать из Cypher |
|----------|------------------|
| `FactWrite.create` | `valid_at`, `invalid_at`, `expired_at`, `reference_time` |
| `FactWrite.update` | `reference_time` |

`Document.ingested_at` / `Document.reference_time` — без изменений. Provenance-даты — lookup по `Chunk → Document`, не на `RELATES_TO`.

---

## Модели (`src/agentmem/models/search.py`)

| Модель / API | Изменение |
|--------------|-----------|
| `DateRange` | Новая модель: `start: datetime \| None`, `end: datetime \| None`; validator — хотя бы одна граница; обе timezone-aware. |
| `SearchFilters` | Удалить `as_of`. Добавить `reference_time_range: DateRange \| None`. `document_metadata`: exact match по примитивам `str \| int \| float \| bool` (§8.2); nested values → validation error. Поля `entity_types`, `entity_uuids`, `predicates` — оставить, **игнорировать** в Step 8. Docstring: pre-filter активен для `source_type`, `source_actor`, `document_metadata`, `document_uuids`, `chunk_uuids`, `reference_time_range`. |
| `EntityHit` | Добавить `matched_via: list[str]` (как у `ChunkHit`). |
| `FactHit` | Удалить `valid_at`, `invalid_at`. Добавить `matched_via: list[str]`. `source_chunk` — не заполнять (Step 9). |
| `KnowledgeBase.search` | Удалить параметр `as_of`; пробросить `filters` в search service. |

---

## Graph layer (`src/agentmem/graph/`)

| Метод | Контракт |
|-------|----------|
| `resolve_allowed_chunk_uuids(session, *, tenant_id, filters: SearchFilters) -> frozenset[str]` | Tenant-scoped. Возвращает chunk UUIDs, прошедшие pre-filter. Пустой set — валидный результат (early empty search). |

**Pre-filter (§8.3):**

1. Базовый набор: все `Chunk` tenant'а, если фильтры не заданы.
2. Document-условия (AND между типами, OR внутри list): `source_type IN …`, `source_actor = …`, `document_uuids IN …`, `document_metadata` — **exact match** по promoted `metadata_{key}` для примитивов `str | int | float | bool` (ключи из `index_keys` при ingest; тип и значение как на `Document` после persist; отсутствующий promoted key → document не матчит). Неподдерживаемый тип значения в filter → validation error на `SearchFilters`. Если `document_metadata` задан, но ни один predicate не построен → **пустой** allowlist (не fallback на весь tenant).
3. **`reference_time_range`:** на `Document.reference_time` — `>= $start` если задан `start`, `<= $end` если задан `end` (inclusive); границы AND между собой и с остальными document-условиями.
4. `chunk_uuids`: ограничение множества; при совместном задании с document-фильтрами — **пересечение**.
5. Результат: `DISTINCT c.uuid` для matching `(Document)-[:HAS_CHUNK]->(Chunk)`.

Pure helpers:

| Функция | Контракт |
|---------|----------|
| `filters_require_pre_filter(filters) -> bool` | true, если задан хотя бы один pre-filter trigger (вкл. `reference_time_range` с валидной границей). |
| `reference_time_predicate(range: DateRange) -> tuple[str, dict]` | Pure: Cypher fragment + params для `d.reference_time` bounds. |

---

## Search (`src/agentmem/search/`)

### Чистая логика (без I/O)

| Функция | Контракт |
|---------|----------|
| `merge_hybrid_hits(fts, vector, *, key_fn, fts_score_fn, vector_score_fn)` | Dedupe по `key_fn`. `score = fts + vector` при обоих каналах; иначе score единственного канала. `matched_via`: `["fulltext"]`, `["vector"]` или оба. Sort DESC по score; truncate `limit`. |
| `merge_chunk_hits(direct, materialized)` | Dedupe по `chunk_uuid`. Union `matched_via`. **Score не менять** при merge duplicate. |
| `pick_best_provenance_chunk(fts_scores: dict[str, float], chunk_uuids: list[str]) -> str` | Chunk с max FTS score query↔content; tie-break — первый в `chunk_uuids`. Пустой input → error (caller guard). |

### Оркестрация — `service.search`

```
require_tenant_id → resolve_search_scope
→ optional: resolve_allowed_chunk_uuids
   → empty set → SearchResults(empty), total_candidates=0
→ embed query once if "entities" | "facts" in scope
→ per scope (независимо, parallel-safe в одной session):
     chunks  → search_chunks(..., allowed?)
     entities→ search_entities_hybrid(...)
     facts   → search_facts_hybrid(...)
→ materialize (if scope includes entities/facts):
     entity hits → ChunkHit(matched_via += "entity_provenance")
     fact hits   → ChunkHit(matched_via += "fact_provenance")
→ merge_chunk_hits(direct FTS, materialized)
→ SearchResults(total_candidates = len(chunks)+len(entities)+len(facts))
```

Ingest lock **не** берётся. `center_entity_uuid`, `expand_adjacent_chunks` — no-op (stub).

### Scope contracts

**`search_chunks`**

- FTS `chunk_content`; `WHERE tenant_id`; при `allowed_chunk_uuids` — `c.uuid IN $allowed`.
- `matched_via=["fulltext"]`; snippet через существующий `_build_snippet`.

**`search_entities_hybrid`** (единый read path для search и classify)

- Каналы: FTS `entity_search` + vector `entity_name_embedding`; оба tenant-scoped.
- `merge_hybrid_hits` → `EntityHit`.
- При pre-filter: post-merge filter или Cypher EXISTS — entity проходит, если OR: `MENTIONS` от allowed chunk **или** incident `RELATES_TO.source_chunk_uuids ∩ allowed ≠ ∅`.
- Export как публичная функция модуля; параметры: `query`, `query_embedding`, `limit`, `allowed_chunk_uuids: frozenset[str] | None`.

**`search_facts_hybrid`**

- Каналы: FTS `fact_search` + vector `fact_embedding`; merge по `fact_uuid`.
- Pre-filter: `ANY source_chunk_uuid IN allowed`.
- Hydrate endpoints + `SourceCitation` по первому provenance chunk (как сейчас); без `valid_at`/`invalid_at`.

**Materialize** — `materialize.py` или helpers в `service.py`

| Hit type | Provenance set | `matched_via` suffix |
|----------|----------------|----------------------|
| Entity | `MENTIONS` chunks ∪ incident `RELATES_TO.source_chunk_uuids` | `"entity_provenance"` |
| Fact | `source_chunk_uuids` | `"fact_provenance"` |

- Один chunk на hit — `pick_best_provenance_chunk` (FTS query↔content по candidate set; fallback — первый uuid).
- Только если соответствующий scope в `search_scope`.
- `search_scope=["chunks"]` — materialize **не** вызывается; `entities`/`facts` пусты.

**Best-chunk FTS:** query `chunk_content` index, filter scores к provenance set; если ни один не scored — fallback первый uuid (deterministic order input list).

---

## Pipeline — unified entity retrieval (`src/agentmem/pipeline/classify_entities.py`)

| Изменение | Детали |
|-----------|--------|
| `_vector_entity_candidates` | Заменить на вызов `search_entities_hybrid(session, tenant_id, query=name, query_embedding=…, limit=k, allowed_chunk_uuids=None)`. |
| `retrieve_entity_candidates` | Без изменений контракта: exact → `[one]`; иначе hybrid. |
| `retrieve_candidates_for_changes` | Embed `change.name` once per item; hybrid retrieval вместо vector-only. |

Classify **не** применяет `SearchFilters` (ingest path). Pre-filter — только в `search()`.

---

## Публичный API (`KnowledgeBase.search`)

| Параметр | Step 8 |
|----------|--------|
| `filters` | Активен (pre-filter + scope restriction). |
| `as_of` | **Удалён**. |
| `search_scope`, `limit`, `snippet_max_chars` | Без изменений семантики. |

---

## Тестирование

| Слой | Файл(ы) | Маркер | Покрытие |
|------|---------|--------|----------|
| Unit | `tests/unit/test_search_merge.py` | — | `merge_hybrid_hits`, `merge_chunk_hits`, `pick_best_provenance_chunk`, `filters_require_pre_filter` |
| Unit | `tests/unit/test_search_prefilter.py` | — | построение WHERE для `document_metadata` (str/int/float/bool), `reference_time_range` (pure) |
| Replay | существующие ingest/classify | `@pytest.mark.replay` | classify reuse hybrid — обновить fixtures при смене embed calls (same count, другой code path — проверить) |
| Integration | `tests/integration/test_search_*.py` | `@pytest.mark.integration` | hybrid entities/facts, materialize в `chunks`, pre-filter (session_id, source_type+actor, **reference_time_range**), empty pre-filter, `search_scope=["chunks"]`, tenant isolation |
| Integration | `tests/integration/test_entity_classify_candidates.py` (новый или расширить) | `@pytest.mark.integration` | exact short-circuit; hybrid = search scope entities (modulo K vs limit) |

Corpus: расширить `fixtures/documents/` + `fixtures/expected/` для metadata pre-filter (multi-doc, `index_keys`) и **reference_time** (два docs с разными `reference_time`); один doc с entity FTS+vector overlap.

Record/replay: новые embed fixtures только если integration добавляет ingest-сценарии; иначе replay без изменений.

---

## Шаги реализации

- [ ] 1. Модели: `DateRange`, `EntityHit.matched_via`, `FactHit` cleanup, `SearchFilters.reference_time_range` / удалить `as_of`
- [ ] 2. Persist: убрать temporal fields с `RELATES_TO` CREATE/UPDATE
- [ ] 3. Graph: `resolve_allowed_chunk_uuids` + pure pre-filter helpers
- [ ] 4. Search pure: merge / materialize helpers + unit tests
- [ ] 5. `search_entities_hybrid`, `search_facts_hybrid`; расширить `search_chunks` (allowed set)
- [ ] 6. `service.search`: pre-filter, materialize, chunk dedupe; wire `filters`
- [ ] 7. Classify: reuse `search_entities_hybrid`
- [ ] 8. Integration tests + fixtures
- [ ] 9. `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Step 9: cross-scope RRF, score cutoff, graph 1-hop, `FactHit.source_chunk`.
- Constraint-фильтры: `entity_types`, `entity_uuids`, `predicates`.
- `center_entity_uuid`, `expand_adjacent_chunks`.
- Step 15: fact event-time (`valid_at`/`invalid_at` на facts, `as_of`, `valid_at_range`). Document `reference_time_range` — **Step 8**.
- Chunk-level metadata filters; comparison operators для metadata.
- Regression corpus / P@5 (Step 10).

## Открытые вопросы

Нет.
