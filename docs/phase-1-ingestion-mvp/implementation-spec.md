# IMPL: Phase 1 — Ingestion MVP

## Ссылка на спецификацию

[`docs/phase-1-ingestion-mvp/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §6.2–§6.7 (ingest), §7.1 / §7.7 (search Phase 1), §9.1 / §9.1.1 / §9.3 (API, delete cascade, IngestReport), инварианты I1–I9.

**Предпосылка:** Phase 0 реализован (`src/agentmem/`: graph CRUD, schema, clients, ingest lock, stub `add_document`).

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Document` | изменён | Удалить property `status`. Добавить promoted keys `metadata_{key}` (string/scalar) при ingest по `index_keys`. Остальные поля без изменений |
| `Chunk` | без изменений | Текст только в `content`; Phase 1 — ровно один chunk на document |
| `Entity` | без изменений | |
| `RELATES_TO` | без изменений | |
| `HAS_CHUNK` | используется ingest | `(Document)-[:HAS_CHUNK]->(Chunk)` — одно ребро в Phase 1 |
| `MENTIONS` | **новый** | `(Chunk)-[:MENTIONS]->(Entity)` — для каждой persist entity из chunk |

`NEXT_CHUNK` в Phase 1 не создаётся.

### Индексы и ограничения

Без новых индексов — Phase 0 покрывает Phase 1:

| Индекс | Использование Phase 1 |
|--------|------------------------|
| `document_content_hash` | uniqueness `(tenant_id, content_hash)` |
| `entity_aliases` | exact entity lookup (canonical + aliases) |
| `fact_hash` | exact fact dedup |
| `chunk_content` (fulltext) | search scope `chunks` |
| `entity_name_embedding` (vector) | search scope `entities` |
| `fact_embedding` (vector) | search scope `facts` |

Fulltext-индексы `entity_search`, `fact_search` создаются в Phase 0, но **не используются** в search Phase 1 (Phase 4).

Promoted `metadata_*` — только properties на `Document`; B-tree индексы под search pre-filter — Phase 4.

### Миграция схемы

| Файл | Изменение |
|------|-----------|
| `src/agentmem/graph/schema.py` | Без новых DDL. Существующие индексы достаточны |
| `src/agentmem/graph/documents.py` | `create_document` — не писать `status`; поддержка promoted metadata properties; `delete_document` — полный каскад §9.1.1 |

**Миграция данных Phase 0 → Phase 1:** property `status` на существующих `Document` игнорируется при read (Pydantic `model_validate` с `extra="ignore"`) или удаляется одноразовым Cypher при apply (optional, не блокер MVP). Новые документы — без `status`.

---

## Модели (`src/agentmem/models/`)

### Новые / изменённые Pydantic-модели

**Enum'ы** — удалить `DocumentStatus` из публичного контракта ingest; enum может остаться deprecated до cleanup CRUD-тестов или удалиться вместе с полем.

| Модель | Изменение |
|--------|-----------|
| `Document` | Убрать `status` |
| `DocumentCreate` | Убрать `status`; ingest path задаёт `chunk_count=1` |
| `DocumentUpdate` | Убрать `status` |
| `IngestReport` | Phase 1 контракт: `document_uuid`, counters, `facts_rejected`, `warnings`, `processing_time_ms`. Убрать `status`, `facts_invalidated` |
| `ExtractedEntity` | **новый** — `name`, `entity_type`, `summary`, `mentions: list[str]` |
| `ExtractedFact` | **новый** — `source_name`, `target_name`, `predicate`, `fact`, optional temporal, optional `evidence` |
| `ExtractionResult` | **новый** — `entities`, `facts` |
| `SearchScope` | **новый** type alias / enum literals: `"chunks" \| "facts" \| "entities"` |
| `SourceCitation` | **новый** — §7.7 |
| `ChunkHit`, `EntitySummary`, `EntityHit`, `FactHit`, `SearchResults` | **новые** — §7.7; Phase 1: `FactHit.source_chunk = None` |

Файлы:

| Файл | Содержимое |
|------|------------|
| `models/extraction.py` | extraction DTO |
| `models/search.py` | search result DTO |
| `models/ingest.py` | обновлённый `IngestReport` |
| `models/document.py` | без `status` |

### Ошибки

Без новых типов. Используются существующие:

| Исключение | Phase 1 |
|------------|---------|
| `AgentMemValidationError` | пустой `tenant_id`, `search_scope=[]`, invalid JSON, missing `source_actor`, duplicate `content_hash` |
| `TenantIngestBusyError` | concurrent ingest (I9) |
| `NotFoundError` | `delete_document` miss |

Hard failure ingest (LLM, Neo4j, необработанное исключение) — проброс исходного исключения или обёртка `AgentMemError`; graph writes откатываются **rollback Neo4j-транзакции**; не `IngestReport`.

---

## Graph layer (`src/agentmem/graph/`)

Все методы — `$tenant_id` в каждом Cypher (I8). Возвращают DTO.

| Модуль | Метод | Назначение |
|--------|-------|------------|
| `documents.py` | `create_document(..., promoted_metadata: dict[str, object])` | CREATE с dynamic `metadata_{key}` SET |
| `documents.py` | `delete_document_cascade` | полный алгоритм §9.1.1 (заменяет Phase 0 minimal delete) |
| `entities.py` | `find_entity_by_normalized_name(tenant_id, normalized: str)` | exact match по `canonical_name` или элементу `aliases[]` после normalize |
| `entities.py` | `merge_entity_aliases(tenant_id, uuid, new_aliases: list[str])` | union aliases, `updated_at` |
| `facts.py` | `find_fact_by_dedup_key(tenant_id, source_uuid, target_uuid, predicate, fact_hash)` | exact dedup lookup |
| `facts.py` | `append_fact_provenance(tenant_id, fact_uuid, chunk_uuid)` | union `source_chunk_uuids` |
| `facts.py` | `list_distinct_predicates(tenant_id)` | DISTINCT `predicate` для extraction prompt |
| `mentions.py` | `create_mention(tenant_id, chunk_uuid, entity_uuid)` | MERGE `(Chunk)-[:MENTIONS]->(Entity)` |
| `mentions.py` | `delete_mentions_for_chunks(tenant_id, chunk_uuids)` | шаг 3 delete cascade |
| `chunks.py` | `list_chunks_for_document` | уже есть / дополнить для cascade |

### Cypher (ключевые фрагменты)

**Entity exact lookup**

```cypher
MATCH (e:Entity {tenant_id: $tenant_id})
WHERE toLower(trim(e.canonical_name)) = $normalized
   OR $normalized IN [a IN e.aliases | toLower(trim(a))]
RETURN e
LIMIT 1
```

> Normalize выполняется в Python (`normalize_entity_name`); Cypher сравнивает с precomputed `$normalized`.

**Fact dedup lookup**

```cypher
MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
      -[r:RELATES_TO {tenant_id: $tenant_id, predicate: $predicate, fact_hash: $fact_hash}]
      ->(b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
```

**Append provenance (merge fact)**

```cypher
MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
SET r.source_chunk_uuids = [x IN r.source_chunk_uuids + $chunk_uuid WHERE NOT x IN r.source_chunk_uuids]
RETURN r
```

**Distinct predicates**

```cypher
MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
RETURN DISTINCT r.predicate AS predicate
ORDER BY predicate
```

**Delete cascade — facts by provenance (шаг 2)**

```cypher
UNWIND $chunk_uuids AS chunk_uuid
MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
WHERE chunk_uuid IN r.source_chunk_uuids
WITH r, collect(chunk_uuid) AS deleting,
     [u IN r.source_chunk_uuids WHERE NOT u IN $chunk_uuids] AS remaining
// sole-source: remaining empty → DELETE r
// multi-provenance: SET source_chunk_uuids = remaining (must stay non-empty)
```

**Orphan entities (шаг 4)**

```cypher
UNWIND $candidate_entity_uuids AS entity_uuid
MATCH (e:Entity {uuid: entity_uuid, tenant_id: $tenant_id})
WHERE NOT (()-[:MENTIONS]->(e))
  AND NOT (e)-[:RELATES_TO {tenant_id: $tenant_id}]-()
  AND NOT ()-[:RELATES_TO {tenant_id: $tenant_id}]->(e)
DELETE e
```

**Chunk FTS search (Phase 1)**

```cypher
CALL db.index.fulltext.queryNodes('chunk_content', $query)
YIELD node AS c, score
WHERE c.tenant_id = $tenant_id
MATCH (d:Document {tenant_id: $tenant_id})-[:HAS_CHUNK]->(c)
RETURN c, d, score
ORDER BY score DESC
LIMIT $limit
```

**Entity vector search**

```cypher
CALL db.index.vector.queryNodes('entity_name_embedding', $limit, $query_embedding)
YIELD node AS e, score
WHERE e.tenant_id = $tenant_id
RETURN e, score
```

**Fact vector search**

```cypher
CALL db.index.vector.queryRelationships('fact_embedding', $limit, $query_embedding)
YIELD relationship AS r, score
WHERE r.tenant_id = $tenant_id
MATCH (a:Entity {tenant_id: $tenant_id})-[r]->(b:Entity {tenant_id: $tenant_id})
RETURN r, a, b, score
```

---

## Pipeline / Search

### Чистая логика (без I/O) — `src/agentmem/pipeline/`

| Модуль | Функция | Правила |
|--------|---------|---------|
| `normalize.py` | `normalize_markdown(text) -> str` | NFC unicode; LF endings; collapse horizontal whitespace (сохранить `\n`); strip trailing spaces per line; заголовки `#` не удалять |
| `normalize.py` | `flatten_json_to_yaml_like(obj) -> str` | §6.2: sorted keys, 2-space indent, `- item` для массивов; `null` → `null`; детерминированный вывод |
| `normalize.py` | `normalize_content(content, content_type) -> str` | dispatch markdown/json |
| `normalize.py` | `compute_content_hash(normalized_text) -> str` | SHA-256 hex |
| `normalize.py` | `normalize_entity_name(name) -> str` | lowercase, collapse whitespace, strip |
| `normalize.py` | `normalize_predicate(raw) -> str` | strip → `upper()` |
| `normalize.py` | `compute_fact_hash(fact_text) -> str` | SHA-256 hex от `normalize_entity_name`-style normalize fact text (lowercase, collapse whitespace, strip) |
| `chunking.py` | `build_single_chunk(normalized_text) -> ChunkDraft` | `index=0`, `chunk_total=1`, `content=normalized_text` |
| `validate.py` | `validate_extracted_entity(entity) -> str \| None` | reject reason или None |
| `validate.py` | `validate_extracted_fact(fact, entities, chunk_text) -> tuple[str, str \| None]` | returns `(normalized_predicate, reject_reason \| None)` |
| `validate.py` | `endpoint_in_fact(name, fact_text) -> bool` | fuzzy token match: normalize; tokenize name on whitespace; каждый token name MUST appear as substring в normalized fact (case-insensitive) |
| `validate.py` | `is_screaming_snake_case(predicate) -> bool` | `^[A-Z][A-Z0-9_]*$` после upper |
| `resolve.py` | `ResolvedEntity` / `ResolvedFact` dataclasses | outcome: created / merged + uuid |
| `resolve.py` | exact-only helpers | без scoring, без LLM |

**Validation gates (Phase 1)** — см. feature spec § validation:

- Fact reject: endpoint-in-fact (I2); `len(fact) < 10`; endpoints not in entity list; invalid predicate
- Entity reject: empty summary; `len(summary) > 300`

**Resolve (exact only):**

- Entity: `normalize_entity_name(name)` → graph lookup → merge (union aliases, keep existing `summary`) или create (`summary` from extraction)
- Fact: после entity resolve → lookup `(source_uuid, target_uuid, predicate, fact_hash)` → merge provenance или create
- Unary: `source_name == target_name` → self-loop (I3)

### Оркестрация — `src/agentmem/pipeline/`

| Модуль | Этап | Кратко |
|--------|------|--------|
| `extract.py` | extract | один LLM call на chunk; structured `ExtractionResult`; prompt с existing predicates |
| `persist_chunk.py` | validate → resolve → plan writes | validate; read-only resolve; embeddings batch; формирует write-plan |
| `ingest.py` | orchestration | полный `add_document`; одна write-транзакция Neo4j в конце |

**Порядок `add_document`:**

Логический порядок feature spec сохраняется; **commit в граф — один раз**, после LLM и embedder (см. ниже).

```
1. require_tenant_id + source_actor validation
2. ingest lock (fail-fast, I9)
3. normalize_content → content_hash          # in-memory
4. build_single_chunk                        # in-memory
5. per chunk (Phase 1 — один):
   a. list_distinct_predicates               # graph READ
   b. extract (LLM, I7)                      # external I/O, без graph write
   c. validate entities/facts                # in-memory → warnings / facts_rejected
   d. resolve entities (exact)               # graph READ → write-plan
   e. resolve facts (exact)                  # graph READ → write-plan
   f. embed: canonical_name(s) + fact text(s) # external I/O
6. ONE Neo4j write transaction:
   CREATE Document + Chunk + HAS_CHUNK (+ promoted metadata)
   CREATE/MERGE entities, facts, MENTIONS (+ embeddings)
   COMMIT
7. return IngestReport
8. finally: release ingest lock
```

**Atomic ingest — одна write-транзакция:**

Все graph writes шага 6 выполняются в **одной** `session.execute_write` / explicit transaction. Любая ошибка Cypher или constraint violation → **rollback транзакции**; в графе не остаётся ни Document, ни частичных merge'ей с pre-existing entities/facts.

| Фаза | Graph I/O | При ошибке |
|------|-----------|------------|
| normalize, validate | нет | exception, граф не тронут |
| extract (LLM) | нет | exception, граф не тронут |
| resolve lookups | READ only | exception, граф не тронут |
| embedder | нет | exception, граф не тронут |
| persist (шаг 6) | WRITE | **rollback txn** — граф как до ingest |

**Почему не одна транзакция на весь pipeline включая LLM:** LLM и embedder — долгие внешние вызовы; держать Neo4j-транзакцию открытой между ними нельзя (timeout, блокировки). Поэтому split: reads + external I/O вне txn, **все writes — в одной txn в конце**.

Реализация: `pipeline/ingest.py` — `async with graph.session() as session:` + `await session.execute_write(_persist_ingest_tx, plan)`; при необработанном исключении driver откатывает txn автоматически. **Compensating delete / `IngestRollbackTracker` не нужны** для ingest.

`delete_document_cascade` — только для явного `delete_document`, не для rollback ingest.

**Soft failure:** validation reject → warning string, increment counter; pipeline продолжается; Document остаётся.

**API forward-compat:** параметры `idempotency_key`, `force`, `chunks` принимаются сигнатурой §9.1, но в Phase 1 **игнорируются** (no-op); `chunks` с len ≠ 1 → `AgentMemValidationError`.

### Search — `src/agentmem/search/`

| Модуль | Назначение |
|--------|------------|
| `scope.py` | `resolve_search_scope(search_scope) -> list[SearchScope]`; `None` → all three; `[]` → validation error |
| `chunks.py` | FTS → `ChunkHit` + `SourceCitation` + snippet |
| `entities.py` | vector → `EntityHit` |
| `facts.py` | vector → `FactHit` (`source_chunk=None`; optional minimal `SourceCitation` from first provenance uuid lookup — без chunk text materialize) |
| `citation.py` | `format_source_citation(document, chunk) -> SourceCitation` | §7.7 label patterns |
| `service.py` | `search(...)` orchestrator — independent channels, no RRF, no LLM |

**Phase 1 search rules:**

- Каналы выполняются **параллельно** (`asyncio.gather`) или последовательно — implementation detail; без cross-channel side effects
- Каждый канал — до `limit` hits
- Query embedding: один вызов `embedder_client.embed([query])` если scope включает `entities` или `facts`
- `filters`, `as_of`, `center_entity_uuid`, `expand_adjacent_chunks` — принять в сигнатуре, **игнорировать** в Phase 1 (Phase 3–4)
- `total_candidates` = sum lengths of three lists (до cap)
- Snippet: excerpt ~`snippet_max_chars` around FTS match position; if 0 or content shorter — full content

### LLM и embeddings (`src/agentmem/clients/`)

| Компонент | Файл | Детали |
|-----------|------|--------|
| Extraction prompt | `pipeline/prompts/extraction.py` | system + user template; chunk text; reference_time; predicate list; policy §6.4 |
| Structured output | `models/extraction.py` | Pydantic schema для `LLMClient.complete_json` |
| Fingerprint | `clients/replay.py` + `ReplayLLMClient` | hash(`model`, `messages`, `response_model`, `max_tokens`) — как Phase 0; смена текста промпта меняет `messages` → новый fingerprint автоматически |

**LLM calls Phase 1:** ровно **1** на chunk (extract). Без gray-zone merge, без summary merge LLM.

**Embeddings Phase 1:**

| Object | Text |
|--------|------|
| Entity | `canonical_name` |
| Fact | `fact` (single line) |

Batch per chunk: один `embedder_client.embed(texts)` для всех новых/merged entities + новых facts (merged fact re-embed optional — Phase 1 может пропустить re-embed на merge, т.к. fact text unchanged).

### Дефолты (`src/agentmem/config.py`)

| Константа | Default | Назначение |
|-----------|---------|------------|
| `MIN_FACT_LENGTH` | `10` | validation gate |
| `MAX_ENTITY_SUMMARY_LENGTH` | `300` | validation gate |
| `DEFAULT_SEARCH_LIMIT` | `20` | `search(limit=…)` |
| `DEFAULT_SNIPPET_MAX_CHARS` | `400` | chunk snippet |
| `DEFAULT_EMBEDDING_DIMENSIONS` | `1536` | без изменений |
| `LLM_MAX_RETRIES` | `3` | без изменений |

---

## Публичный API (`src/agentmem/api/` — `KnowledgeBase`)

| Мethod | Вход | Выход | Lock |
|--------|------|-------|------|
| `add_document(...)` | feature spec + §9.1 | `IngestReport` | **ingest lock** |
| `delete_document(tenant_id, uuid)` | | `None` | нет — full cascade §9.1.1 |
| `search(query, *, tenant_id, limit=20, search_scope=None, snippet_max_chars=400, …)` | | `SearchResults` | нет |

**Wiring:**

| Компонент | Файл |
|-----------|------|
| `KnowledgeBase.add_document` | делегирует `pipeline/ingest.run_add_document` |
| `KnowledgeBase.delete_document` | `graph/documents.delete_document_cascade` |
| `KnowledgeBase.search` | `search/service.search` |

`create_knowledge_base` — без изменений сигнатуры; internal wiring search + pipeline modules.

---

## Тестирование

### Record/replay

Extraction prompt **новый** → после реализации локально:

```bash
AGENTMEM_FIXTURE_MODE=record-missing uv run pytest -m replay
AGENTMEM_FIXTURE_MODE=record-missing uv run pytest -m integration
```

Fixtures: `tests/fixtures/llm/` (extraction calls), `tests/fixtures/embeddings/` (entity/fact/search query embeddings).

Fingerprint — по содержимому запроса (§3.2 testing principles): LLM — `model` + полные `messages` + `response_model` + `max_tokens`; embeddings — `model` + ordered input texts. Отдельный `prompt_version` **не нужен** — текст промпта уже входит в `messages`.

### Матрица тестов

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit — normalize | `tests/unit/test_normalize_markdown.py`, `tests/unit/test_normalize_json.py`, `tests/unit/test_content_hash.py` | — | golden strings |
| Unit — validate | `tests/unit/test_extraction_validate.py` | — | synthetic entities/facts |
| Unit — resolve helpers | `tests/unit/test_exact_resolve.py` | — | in-memory names |
| Unit — search scope | `tests/unit/test_search_scope.py` | — | |
| Replay — extraction | `tests/unit/test_extraction_replay.py` | `@pytest.mark.replay` | `tests/fixtures/llm/` |
| Integration — ingest happy path | `tests/integration/test_add_document_ingest.py` | `@pytest.mark.integration` | Neo4j + replay |
| Integration — validation soft fail | `tests/integration/test_add_document_validation.py` | `@pytest.mark.integration` | replay with fixture doc returning invalid predicate |
| Integration — entity merge | `tests/integration/test_add_document_entity_dedup.py` | `@pytest.mark.integration` | two ingests |
| Integration — fact merge | `tests/integration/test_add_document_fact_dedup.py` | `@pytest.mark.integration` | |
| Integration — hard failure txn rollback | `tests/integration/test_add_document_txn_rollback.py` | `@pytest.mark.integration` | inject Neo4j error mid write-txn; assert Document absent и pre-existing merge не изменён |
| Integration — delete cascade | `tests/integration/test_delete_document_cascade.py` | `@pytest.mark.integration` | sole-source + multi-provenance |
| Integration — promoted metadata | `tests/integration/test_index_keys.py` | `@pytest.mark.integration` | |
| Integration — search default scope | `tests/integration/test_search.py` | `@pytest.mark.integration` | ingest + query |
| Integration — search scope filter | `tests/integration/test_search_scope.py` | `@pytest.mark.integration` | |
| Integration — tenant isolation search | `tests/integration/test_search_tenant_isolation.py` | `@pytest.mark.integration` | |

**Обновить существующие тесты:**

| Файл | Изменение |
|------|-----------|
| `tests/integration/test_document_crud.py` | убрать assertions на `status` |
| `tests/integration/test_add_document_lock.py` | ожидать real ingest duration / stub removal |
| `tests/unit/test_document_validation.py` | без `DocumentStatus` |

**Regression corpus (~10 docs):** минимальный набор в Phase 1 — **2–3** документа в `tests/fixtures/documents/` для integration ingest+search; полный corpus ~10 — Phase 5. Expected YAML в `tests/fixtures/expected/` — semantic checks (`fact_contains`, entity names).

### Команды

```bash
uv run pytest -m "not integration"
uv run pytest -m integration
```

---

## Шаги реализации

- [ ] 1. **Модели** — убрать `Document.status`; Phase 1 `IngestReport`; `extraction.py`, `search.py`
- [ ] 2. **Config** — validation/search defaults
- [ ] 3. **Pipeline pure** — `normalize.py`, `chunking.py`, `validate.py`, `compute_fact_hash`
- [ ] 4. **Unit tests** — normalize, validate, search_scope (шаг 4 по template — после pure logic)
- [ ] 5. **Graph layer** — `mentions.py`, entity/fact lookup+merge, `delete_document_cascade`, promoted metadata on create
- [ ] 6. **Extraction** — prompt, `extract.py`, replay fingerprint
- [ ] 7. **Pipeline orchestration** — `persist_chunk.py`, `ingest.py` (single write txn)
- [ ] 8. **Search** — `search/` modules, `KnowledgeBase.search`
- [ ] 9. **Wire `add_document`** — replace stub; ingest lock holds full pipeline
- [ ] 10. **Replay tests** — extraction fixtures (`record-missing`)
- [ ] 11. **Integration tests** — сценарии feature spec
- [ ] 12. **Прогон** — `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

Multi-chunk chunker, `NEXT_CHUNK`, pre-chunked `chunks[]`, fuzzy/gray-zone resolve, LLM summary merge, temporal invalidation, idempotency/`force`, hybrid RRF, provenance materialize, FTS по entity/fact fields, search metadata pre-filter, graph expansion, score cutoff tuning, evidence/citation gates, `get_entity` / `get_fact` enrichment, regression corpus ~10 docs, async job queue.

---

## Решённые вопросы

| # | Вопрос | Решение |
|---|--------|---------|
| 1 | `fact_hash` algorithm | SHA-256 hex от normalized fact text (lowercase, collapse whitespace, strip) — independent от `(source, target, predicate)`; dedup key = all four |
| 2 | Endpoint-in-fact «fuzzy token match» | Каждый whitespace-token имени (после normalize) должен встречаться как substring в normalized fact; binary — оба endpoints; unary — один endpoint ≥ 1 раз |
| 3 | Rollback при hard failure | **Neo4j transaction rollback** — все writes ingest в одной txn; compensating delete не используется |
| 4 | Document persist до extract (feature spec) | Логический порядок pipeline; **физический commit** Document+Chunk+entities+facts — одним txn **после** extract/validate/resolve/embed |
| 5 | Search `FactHit.source` в Phase 1 | Minimal `SourceCitation` из lookup first `source_chunk_uuid` (document title, index/total); `source_chunk=None` — без materialize chunk text |
| 6 | Re-embed on fact merge | Не требуется — fact text не меняется при merge provenance |
| 7 | `idempotency_key` / `force` / `chunks` в API | Принимаются, игнорируются Phase 1; `chunks` с len ≠ 1 → validation error |
| 8 | Parallel vs sequential search channels | `asyncio.gather` допустим — каналы independent |
| 9 | `prompt_version` для replay | **Не нужен** — fingerprint по `ReplayLLMClient`: model + messages + response_model + max_tokens; изменение промпта = новый hash |

---

## Открытые вопросы

*(нет — при появлении блокеров зафиксировать здесь до согласования)*
