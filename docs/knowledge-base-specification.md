# Спецификация: agentmem

> Черновик спецификации для планирования разработки.  
> Цель: универсальная инкрементальная knowledge base на Neo4j для произвольных текстовых документов (Markdown, JSON-as-text), без привязки к предметной области.

---

## 1. Назначение и границы

### 1.1. Что строим

**agentmem** — библиотека и сервис, который:

1. Принимает **документы** (Markdown или JSON, на первом этапе — только текстовое содержимое).
2. **Инкрементально** извлекает сущности и факты и добавляет их в граф Neo4j.
3. Поддерживает **темпоральность фактов** (когда факт стал истинным / перестал быть истинным).
4. **Не дублирует** сущности и факты при повторной загрузке paraphrase-вариантов.
5. Обеспечивает **быстрый поиск без LLM**: гибридный retrieval + алгоритмический rerank + cutoff.
6. Работает в режиме **multi-tenant**: все данные изолированы по `tenant_id`; каждый read/write обязан его указывать.
7. Гарантирует **последовательный ingest документов** в пределах одного `tenant_id` (§2.3) — защита resolve/merge от race conditions.

### 1.2. Источники документов (одинаковый pipeline)

| Источник | Формат на входе | Примечание |
|----------|-----------------|------------|
| Refined HTML → Markdown | `.md` | Основной кейс web ingestion |
| PDF → Markdown | `.md` | Конвертация вне agentmem |
| Диалог user ↔ agent | `.md` или structured JSON | Один document на **сообщение** или на сессию; тип через `source_type` (§1.4) |
| Документ, созданный агентом | `.md` / JSON | `source_type=agent_document`, `source_actor=AGENTNAME` |

Предметная область **не влияет** на pipeline: отличия только в содержимом текста и **дескriptorе источника**, не в коде extraction.

### 1.3. Тип источника документа (provenance origin)

Библиотека **не парсит** диалоги и **не строит** saga/community graph (см. non-goals), но каждый `Document` обязан нести **явный descriptor происхождения** — чтобы в search, UI и audit было видно *откуда* знание: файл, сообщение пользователя, ответ агента, документ агента.

**First-class поля на `Document` (не прятать только в `metadata`):**

```
source_type: enum       // см. таблицу ниже
source_actor: string?   // имя отправителя; REQUIRED для message-типов
```

Thread/session grouping — через **`metadata`** (например `session_id`, `thread_id`) + `index_keys`, не first-class поле.

| `source_type` | `source_actor` | Пример label в citation |
|---------------|----------------|-------------------------|
| `file` | `null` | «Q3 Report.pdf» (из `title`) |
| `user_message` | `USERNAME` | «User alice: …» |
| `agent_message` | `AGENTNAME` | «Agent researcher: …» |
| `agent_document` | `AGENTNAME` | «Agent researcher document: …» |

**Правила:**

- `user_message` / `agent_message` / `agent_document` → `source_actor` **обязателен** (API validation error иначе).
- Склейка turn'ов в thread (session id и т.п.) — **metadata** + `index_keys`; agentmem **не** создаёт рёбер между documents одного thread.
- Парсинг «`User: hello`» из текста — **вне библиотеки** (harness/agent layer). agentmem принимает уже выделенное body + typed source.

**Связь с Graphiti (что не переносим vs что заменяем):**

| Graphiti | agentmem |
|----------|-----|
| `EpisodeType.message`, speaker extraction в prompt | `source_type` + `source_actor` на Document (explicit, no LLM guess) |
| `Saga`, `NEXT_EPISODE`, `HAS_EPISODE` | **Non-goal** — клиент группирует documents через metadata |
| Community detection | **Non-goal** — опционально поверх API позже |

**Search / filter:** `source_type`, `source_actor` — dedicated properties; thread/session — через `document_metadata` (§8).

### 1.4. Non-goals (v1)

- Поддержка FalkorDB, Kuzu, Neptune и других graph backends.
- Multimodal (изображения, аудио) — только текст.
- LLM в query path (reranking, summarization ответа, agentic retrieval).
- **Community detection** — автоматическая кластеризация entity/fact communities внутри библиотеки.
- **Saga graph** — `NEXT_EPISODE` / `HAS_EPISODE` / ordered episode chains между documents (клиент группирует через metadata).
- **Dialog turn parser** — автоматическое разбиение текста «Speaker: …» на documents; harness делает это до `add_document`.
- Real-time streaming ingestion (batch / async job достаточно).
- Автоматическое удаление документов из графа по TTL / lifecycle policy (явный `delete_document` с каскадом — §9.1.1 — in scope).

---

## 2. Принципы проектирования

### 2.1. Chunk-first pipeline

Единица extraction — **chunk**, не document и не «batch документа в конце». В prompt **не** передаётся текст других chunks и других documents; **исключение** — structured carry-over entities/facts предыдущего chunk **того же document** (§6.4, I7).

**Основной цикл** (для каждого chunk, последовательно):

```
1. Chunking (§6.3) — один раз на document; Phase 1 — один chunk без split

2–5. Per-chunk pipeline (§6.4) — до четырёх LLM-шагов; extract-шаги (2a, 2c) возвращают **только изменения** относительно carry-over; classify-шаги (2b, 2d) вызывают LLM **только для items из output предыдущего extract-шага**, не для всего carry-over:
     2a. Extract entities (name, summary) → список изменений
     2b. Dedup & classify entities → target set (carry-through + insert | update | unchanged для items 2a)
     2c. Extract facts (fact, source, target) → список изменений
     2d. Dedup & classify facts → target set (carry-through + insert | update | unchanged для items 2c)

6. Persist — одна Neo4j-транзакция на chunk: все writes после завершения шагов 2a–2d
```

**Контекст между chunks одного document:** шаги 2a и 2c получают **target set** entities/facts **предыдущего chunk** (in-memory carry-over), чтобы LLM могла вернуть **updates** (изменённые name/summary/fact), а не re-invent сущности документа. Carry-over — не substitute текста chunk: новые entities/facts по-прежнему должны опираться на **текст текущего chunk** (I7). Записи carry-over **без изменений** в output 2a/2c уже прошли classify на предыдущем chunk — в 2b/2d **не** попадают; target set текущего chunk включает их алгоритмически (carry-through).

Resolve против **текущего графа tenant** (exact + vector candidate retrieval — §6.6.1) выполняется на шагах 2b и 2d; финальное решение unchanged/update/insert — **алгоритмически** по structured output LLM + validation gates. Отложенный «document-level dedup в памяти в конце» — **не используем**.

**Short IDs в LLM prompt:** при передаче существующих uuid (граф, carry-over предыдущего chunk) — **короткий id** (напр. первая секция uuid до `-`); в post-processing результатов LLM — **remap** на полные uuid перед persist.

**Инварианты** (результат pipeline, не graphiti-стадии):

| ID | Инвариант | Где обеспечивается |
|----|-----------|-------------------|
| I1 | У каждого `RELATES_TO` непустой `source_chunk_uuids` | Persist после merge |
| I2 | Endpoints факта упоминаются в тексте `fact` | **Не** structural gate в целевом pipeline (§6.4); Phase 1 interim |
| I3 | Unary facts — self-loop `RELATES_TO` (`source == target`); binary facts — distinct endpoints | Validate + persist (§4.2, §6.5) |
| I4 | Entity dedup/classify — LLM + candidate retrieval; persist только после validation | Steps 2b + §6.5 |
| I5 | Fact dedup/classify — semantically same → merge, union `source_chunk_uuids` | Steps 2d + §6.5 |
| I6 | Противоречие по predicate → invalidation, не silent overwrite | Temporal (§5.2) |
| I7 | **Новые** entities/facts — только из **текста текущего chunk**; допустим carry-over target set **предыдущего chunk того же document** для updates; текст других chunks/documents и world knowledge — запрещены | Prompt policy (§6.4.1, §6.4.3) |
| I8 | Все узлы/рёбра scoped by `tenant_id` | Schema + queries |
| I9 | Один активный ingest document на `tenant_id` | Ingest lock (§2.3) |

### 2.2. Multi-tenancy

**Решение:** один Neo4j database, логическая изоляция через **`tenant_id`** на каждом узле и ребре (не `group_id`-as-database как в Graphiti).

| Правило | Описание |
|---------|----------|
| **Обязательность при записи** | `tenant_id` — required параметр `add_document` и всех write-операций |
| **Обязательность при чтении** | `tenant_id` — required параметр `search`, `get_entity`, `get_fact`, `get_document`; запрос без него → ошибка |
| **Scope всех Cypher-запросов** | Каждый MATCH/WHERE включает `tenant_id = $tenant_id` |
| **Entity dedup** | Только внутри tenant: «Acme Corp» tenant A ≠ «Acme Corp» tenant B |
| **Idempotency** | `content_hash` уникален в пределах `(tenant_id, …)` |
| **Индексы** | Composite: `(tenant_id, …)` на все lookup/vector/fulltext индексы |

`tenant_id` — opaque string (UUID или slug), задаётся клиентом. agentmem не управляет lifecycle tenant'ов (создание/биллинг — вне scope).

### 2.3. Последовательный ingest на tenant

**Проблема:** при параллельном `add_document` для одного tenant два pipeline'а одновременно читают graph state, резолвят entities и dedup'ят facts — оба могут не увидеть writes друг друга → дубликаты нод/рёбер и неконсистентный merge (тот же класс проблем, что within-batch race в Graphiti, но на уровне tenant).

**Правило (обязательное):**

| Scope | Concurrency |
|-------|-------------|
| **Разные `tenant_id`** | Параллельный ingest **разрешён** |
| **Один `tenant_id`** | **Строго один** активный ingest документа; второй вызов → исключение |
| **Search / read** | Параллельно с ingest **разрешены** (read не берёт ingest lock) |

**Tenant ingest lock:**

- Захватывается в **начале** `add_document`, освобождается в `finally` (success / failure / rollback).
- Держится на всём pipeline: chunking → per-chunk steps 2a–2d (LLM) → single transaction persist (§6.6.2).
- **Реализация v1:** in-process `asyncio.Lock` per `tenant_id` внутри библиотеки. **Без Redis, без отдельных lock-сервисов** — только Neo4j (данные) + память процесса (сериализация ingest).
- **Deployment assumption:** один worker process на deployment (или клиентская очередь per tenant). Несколько процессов, пишущих в один tenant, — out of scope v1; ответственность клиента не запускать parallel workers без очереди.

**Исключение при конфликте:**

```python
class TenantIngestBusyError(AgentMemError):
    """Raised when add_document called while another ingest is active for this tenant_id."""
    tenant_id: str
    active_document_uuid: str | None  # if known
```

Клиент обязан **сериализовать очередь** документов per tenant (in-process queue, job worker, agent harness). agentmem не принимает «fire-and-forget» parallel uploads для одного tenant.

**Chunks внутри одного document:** обрабатываются **последовательно** — после каждого chunk graph уже обновлён; следующий chunk resolve'ится против актуального состояния tenant (entities + facts уже в Neo4j).

### 2.4. Разделение write path и read path

| Этап | LLM | Embeddings | Алгоритмы |
|------|-----|------------|-----------|
| Ingestion | Да (4 шага per chunk, §6.4) | Да | Да (validation, candidate retrieval, classify) |
| Search | **Нет** | Да (query embedding) | Да (BM25, RRF, cutoff) |

### 2.5. Cheap-model-first

Merge/dedup/extraction должны работать на моделях уровня **DeepSeek V3**, **MiMo-V2.5**, **GPT-4o-mini** и аналогах. Качество обеспечивается **структурой pipeline и deterministic gates**, а не силой frontier-модели.

### 2.6. Datetime convention (UTC+0)

Все datetime в API и графе — **UTC+0**. Локальные timezone и offset'ы клиента библиотека **не** интерпретирует.

| Правило | Описание |
|---------|----------|
| **Ответственность клиента** | При `add_document` (`reference_time`) и `search` (`SearchFilters.reference_time_range`; Step 11+ — `as_of`, `valid_at_range`) передавать моменты времени в **UTC+0** |
| **Naive `datetime`** | Без `tzinfo` трактуется как UTC wall time; перед persist/query нормализуется в UTC-aware |
| **Aware non-UTC** | Конвертируется в UTC (страховка); предпочтительно передавать UTC явно |
| **Хранение в Neo4j** | `Document.ingested_at`, `Document.reference_time`, `Entity.created_at` / `updated_at`, `RELATES_TO.created_at` и темпоральные поля (Step 11+) — UTC+0 |

Сравнения (`reference_time_range`, temporal filters) выполняются в одной шкале UTC; смешивать локальное время клиента с UTC в API **не** поддерживается.

---

## 3. Что взять из Graphiti (паттерны)

### 3.1. Сохранить

| Паттерн | Описание | Адаптация в agentmem |
|---------|----------|-----------------|
| **Bi-temporal facts** | `valid_at`, `invalid_at`, `expired_at`, `reference_time` на ребрах | Ядро temporal model; явная семантика полей (см. §5) |
| **Episode = provenance unit** | Документ как узел-источник | `Document` (контейнер) → `Chunk` (единственный носитель текста); факты всегда через chunk |
| **NEXT_EPISODE chain** | Связность эпизодов в saga | `HAS_CHUNK` + `NEXT_CHUNK` для упорядоченных фрагментов документа (§4.2) |
| **EntityEdge с natural language fact** | Ребро хранит `fact` + embedding | Сохранить; добавить `fact_hash`, `predicate` |
| **Hybrid search recipes** | BM25 + cosine + RRF | Основа read path; убрать cross-encoder reranker |
| **SearchFilters** | Фильтры по provenance, document metadata, `reference_time_range`, entity/fact constraints, fact event-time (Step 11+) | §7.2, §8 |
| **Incremental add, no batch recompute** | Каждый документ обрабатывается отдельно | Per-chunk extract → resolve против графа → persist (§2.1) |
| **OpenAI-compatible LLM/embedder clients** | OpenRouter, Azure, Ollama | Сохранить как transport layer |
| **Structured output (Pydantic)** | JSON schema для extraction | Четыре structured calls per chunk (§6.4) |
| **Neo4j vector index + fulltext** | Индексы на embeddings и текст | Единственный storage driver |

### 3.2. Не переносить

| Anti-pattern Graphiti | Проблема | Решение agentmem |
|----------------------|----------|-------------|
| Два extraction mode (combined vs separate) | Разное поведение, self-edges в одном path | **Четыре** фиксированных шага per chunk (§6.4) + strict validation |
| `previous_episodes` в edge extraction | Cross-document contamination | Текст текущего chunk + carry-over prior chunk **same document**; без cross-document (I7) |
| Dedup только exact string match | Paraphrase duplicates | Candidate retrieval (exact + vector) + LLM classify (§6.4.2, §6.4.4) |
| Document-level dedup batch в памяти | Дубликаты при overlap / late merge | **Per-chunk** classify против Neo4j; persist одной транзакцией на chunk |
| Parallel edge resolve без within-batch dedup | Дубликаты в одном batch | Sequential chunks + tenant lock; persist после каждого chunk |
| Parallel bulk `add_episode` | Cross-episode dedup races | **Tenant ingest lock** — один document per tenant (§2.3) |
| Node summary = concat edge facts / per-chunk snippets | Рост без сжатия, усиление ошибок | Extract summary per chunk; update через step 2a + classify step 2b |
| LLM dedup без fallback | Silent failure → duplicates | Post-validation gates + conservative default на classify (§6.5) |
| Fuzzy node dedup threshold 0.9 без alias registry | `Tarasenko` ≠ `Evgeny Tarasenko` | Canonical names + alias index |
| `group_id` как multi-database hack | Сложность, неявная изоляция | Явный **`tenant_id`** на всех узлах/рёбрах + mandatory filter (§2.2) |
| 4 graph backends | Рас dispersion усилий | Только Neo4j |
| Cross-encoder rerank в search | Latency + extra model | RRF / MMR / score cutoff |

---

## 4. Модель данных (Neo4j)

### 4.0. Document и Chunk — иерархия, не «равные объекты»

**Document** и **Chunk** — не peer-объекты одного уровня. Это контейнер и его части:

```
Document (metadata, hash)
    └── Chunk[0] (text) ──NEXT_CHUNK── Chunk[1] ──NEXT_CHUNK── …
```

| Роль | Document | Chunk |
|------|----------|-------|
| Уровень | Контейнер ingestion | **Единственная** единица текста и extraction |
| Текст | **Не хранит** body (только `content_hash` от полного текста) | Хранит `content` |
| Extraction | Не участвует | LLM extract **всегда** по chunk |
| Provenance facts | — | `source_chunk_uuids` **на ребре** `RELATES_TO` (§4.2.1); `MENTIONS` для traversal |
| Количество | 1 на upload | **Всегда ≥ 1**; каждый chunk знает `index` и `chunk_total` |

**Единообразие:** короткий документ не обрабатывается «особым путём без chunks». Ingest **всегда** создаёт `chunk_count ≥ 1`. Если текст помещается в один фрагмент — один `Chunk` с полным содержимым, рёбра `NEXT_CHUNK` не создаются.

Полный текст документа при необходимости собирается обходом цепочки chunks (или `WHERE document_uuid ORDER BY index`).

### 4.1. Узлы

#### `Document`

Контейнер ingestion: метаданные, idempotency, статус. **Не дублирует** body текста — текст живёт только на chunks.

```
Document {
  uuid: string              // PK
  tenant_id: string         // REQUIRED — partition key (§2.2)
  title: string             // optional, derived from first heading or metadata
  content_type: enum        // "markdown" | "json" — формат body, не происхождение
  source_type: enum         // file | user_message | agent_message | agent_document (§1.3)
  source_actor: string?     // USERNAME / AGENTNAME; required for user_message, agent_message, agent_document
  content_hash: string      // SHA-256 полного normalized текста; unique per tenant
  ingested_at: datetime     // UTC+0 — момент записи в KB (§2.6)
  reference_time: datetime  // UTC+0 — document anchor; default: ingested_at (§2.6)
  metadata: map             // arbitrary user metadata (indexed keys, см. §8)
  chunk_count: int          // >= 1 после успешного ingest
}
```

**Lifecycle status отсутствует:** Document persist'ится **только** после успешного ingest. Hard failure → rollback writes этого вызова + exception caller'у. Progress/UI — ответственность клиента; библиотека не хранит `pending` / `processing` / `failed` / `completed`.

#### `Chunk`

Единственный носитель текста. **Каждый** ingest создаёт минимум один chunk.

```
Chunk {
  uuid: string
  tenant_id: string          // REQUIRED — denormalized from Document for query isolation
  document_uuid: string
  index: int                 // 0-based position within document (0 … chunk_total−1)
  chunk_total: int           // total chunks in parent document; denormalized from Document.chunk_count
  content: string            // fragment text (for single-chunk doc = full document body)
  metadata: map              // inherited from document + optional chunk-specific overrides
}
```

**Search:** на Chunk **нет embedding** — только fulltext index на `content` (§7). Semantic search идёт по `Entity.name_embedding` и `RELATES_TO.fact_embedding`; hit materialize'ится в chunk через provenance.

**`chunk_total` на каждом chunk:** denormalized копия `Document.chunk_count`, проставляется **одинаковым** на все chunks документа при ingest. Нужна для citation в search results без join к `Document` (`"DocTitle, part 3 of 5"`).

| Документ | `index` | `chunk_total` | Display label |
|----------|---------|---------------|---------------|
| Single-chunk | 0 | 1 | `"DocTitle"` или `"DocTitle, part 1 of 1"` (policy API) |
| Multi-chunk | 2 | 5 | `"DocTitle, part 3 of 5"` (1-based: `index + 1`) |

**Инвариант:** после завершения ingest все chunks одного `document_uuid` имеют одинаковый `chunk_total`, и множество `index` = `{0, …, chunk_total − 1}` без пропусков.

**Синхронизация:** `chunk_total` пишется после финализации chunking, до extraction. `Document.chunk_count` и `Chunk.chunk_total` — одно значение; источник истины при read — поле на `Document`, на chunk — cache для display.

#### `Entity`

```
Entity {
  uuid: string
  tenant_id: string          // REQUIRED
  canonical_name: string     // display / primary name
  summary: string            // consolidated description; see §6.4.1–6.4.2
  name_embedding: float[]    // embedding of canonical_name
  entity_type: string        // optional: Person, Organization, Location, ...
  aliases: string[]          // normalized alias strings
  created_at: datetime       // UTC+0 (§2.6)
  updated_at: datetime       // UTC+0 (§2.6)
}
```

**Правило:** в графе одна `Entity` на реальный объект **в пределах tenant**. Варианты написания — в `aliases`, не отдельные ноды.

### 4.2. Рёбра

#### `RELATES_TO` (Fact edge)

Основное ребро знания. Направленное. **Binary facts** связывают две distinct `Entity`. **Unary facts** (атрибуты одной сущности: «CompanyX founded in 2020») кодируются **self-loop**: `(Entity)-[:RELATES_TO]->(Entity)` с тем же uuid на обоих концах; predicate несёт тип атрибута (`FOUNDED_IN`, `HAS_REVENUE`, …). Направление self-loop семантически не используется — display и search опираются на `fact` text.

```
RELATES_TO {
  uuid: string
  tenant_id: string          // REQUIRED
  predicate: string          // WORKS_AT, LOCATED_IN, ... SCREAMING_SNAKE_CASE (§6.4: free + prefer reuse)
  fact: string               // natural language, self-contained
  fact_embedding: float[]
  fact_hash: string          // normalized hash for exact dedup
  
  // Temporal (bi-temporal lite)
  valid_at: datetime?        // when relationship became true (event time)
  invalid_at: datetime?      // when relationship stopped being true
  expired_at: datetime?      // when this edge record was superseded in KB
  reference_time: datetime   // document reference time used during extraction
  
  created_at: datetime
  source_chunk_uuids: string[]  // provenance: chunks that asserted this fact (§4.2.1)
}
```

#### 4.2.1. Provenance — metadata на fact-ребре, не отдельное ребро

**Fact** в Neo4j — это relationship `RELATES_TO` между двумя нодами `Entity`. Relationship **не может быть концом другого relationship**, поэтому provenance — **не** `(Chunk)-[:SUPPORTED_BY]->(RELATES_TO)`.

Provenance хранится **properties на самом `RELATES_TO`**:

| Property | Тип | Смысл |
|----------|-----|--------|
| `source_chunk_uuids` | `string[]` | UUID chunks, из которых извлечён этот fact (extraction unit) |

**Правила:**

- При первом persist — один chunk UUID (тот, из которого extract).
- При dedup merge того же fact из другого chunk — **append** UUID в массив (не новое ребро).
- Document **не** дублируется на fact: `Chunk.document_uuid` → `Document` при citation и metadata filters.
- Минимум один chunk UUID обязателен (инвариант I1).

**Логическая цепочка** (для UI / audit, не отдельные рёбра provenance):

```
(Entity)-[:RELATES_TO {source_chunk_uuids: […]}]->(Entity)
              ↑
         chunk UUID → (Chunk)-[:…]-(Document)
```

**Cypher (conceptual):**

```cypher
(e1:Entity)-[r:RELATES_TO {
  fact: "Tarasenko is CTO of Neoncorte Bio",
  predicate: "WORKS_AT",
  source_chunk_uuids: ["chunk-uuid-1"]
}]->(e2:Entity)

// Unary fact (self-loop)
(e:Entity {canonical_name: "CompanyX"})-[r:RELATES_TO {
  fact: "CompanyX was founded in 2020",
  predicate: "FOUNDED_IN",
  valid_at: datetime("2020-01-01"),
  source_chunk_uuids: ["chunk-uuid-2"]
}]->(e)
```

Citation / document metadata at search time:

```cypher
UNWIND r.source_chunk_uuids AS chunk_uuid
MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})
MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
```

#### `HAS_CHUNK`

```
(Document) -[:HAS_CHUNK]-> (Chunk)
```

Связь документа с **первым** chunk (`index = 0`). Создаётся **всегда** (у каждого document ≥ 1 chunk). Остальные chunks — через цепочку `NEXT_CHUNK`.

#### `NEXT_CHUNK`

```
(Chunk) -[:NEXT_CHUNK {index: int}]-> (Chunk)
```

Цепочка упорядоченных фрагментов **внутри одного документа**. Паттерн по мотивам `NEXT_EPISODE` в Graphiti.

**Зачем нужно (помимо поля `index`):**

| Use case | Описание |
|----------|----------|
| Ordered traversal | Пройти документ start-to-end без sort по property |
| Context expansion | При search hit в chunk N — подтянуть N−1 / N+1 для citation snippet |
| Integrity checks | Detect gaps / orphaned chunks при ingest |
| Future features | Section-aware summarization, incremental re-index одного chunk |

**Ingestion:** при создании chunks строится linked list:  
`Document → HAS_CHUNK → Chunk[0] → NEXT_CHUNK → Chunk[1] → …`  
Если `chunk_count = 1` — только `HAS_CHUNK`, без `NEXT_CHUNK`.

`index` на узле Chunk — source of truth; property `index` на ребре `NEXT_CHUNK` опционально (redundant, для debug).

#### `MENTIONS`

```
(Chunk) -[:MENTIONS]-> (Entity)
```

Chunk упомянул сущность при extraction (для graph traversal при search). **Не** provenance: fact привязан к chunk через `source_chunk_uuids` на `RELATES_TO`, не через `MENTIONS`.

#### `ALIAS_OF` (optional v1.1)

```
(Entity)-[:ALIAS_OF]->(Entity)   // только если canonical merge отложен
```

На v1 предпочтительно inline `aliases[]` без отдельного ребра.

### 4.3. Индексы Neo4j

Все индексы **tenant-scoped** — composite key начинается с `tenant_id`.

| Индекс | Поля | Назначение |
|--------|------|------------|
| Unique | `(tenant_id, Document.content_hash)` | Idempotency per tenant |
| Vector | `(tenant_id)` + `Entity.name_embedding`, `RELATES_TO.fact_embedding` | Semantic search (facts/entities → resolve to chunks) |
| Fulltext | `(tenant_id)` + `Chunk.content`, `Entity.canonical_name`, `Entity.aliases`, `Entity.summary`, `RELATES_TO.fact` | BM25 / keyword; **Chunk.content — primary FTS** (§7) |
| B-tree | `(tenant_id, Document.metadata_*)` promoted keys | Metadata filters |
| B-tree | `(tenant_id, Document.source_type)`, `(tenant_id, Document.source_actor)` | Source filters |
| B-tree | `(tenant_id, RELATES_TO.fact_hash)` | Exact dedup |
| B-tree | `(tenant_id, Entity.aliases)` | Entity resolution |
| B-tree | `(tenant_id, Chunk.document_uuid, Chunk.index)` | Chunk lookup by document |

---

## 5. Темпоральная модель

### 5.1. Семантика полей (по мотивам Graphiti, уточнённая)

| Поле | Смысл | Пример |
|------|-------|--------|
| `valid_at` | Момент, когда факт **стал истинным** (event time) | 2022-07-05 — Вася начал работать в CompanyX |
| `invalid_at` | Момент, когда факт **перестал быть истинным** | 2024-07-05 — Вася ушёл из CompanyX |
| `expired_at` | Момент, когда **запись в KB** была заменена новым фактом | системное поле при invalidation |
| `reference_time` | Время документа-источника для разрешения «last week» | timestamp документа |

### 5.2. Правила обновления

**Сценарий A — новый факт, не конфликтует:**  
`Vasya WORKS_AT CompanyX, valid_at=2022-07-05` → новое ребро.

**Сценарий B — смена значения того же predicate:**  
`Vasya WORKS_AT CompanyY, valid_at=2024-07-05` →  
1. Найти активные `Vasya WORKS_AT *` (тот же **exact** `predicate`, §14).  
2. Установить `invalid_at = 2024-07-05` (или `valid_at нового - 1 day` по policy) на старом.  
3. Создать новое ребро.

**Сценарий C — уточнение без смены истины:**  
«CTO of Neoncorte Bio» vs «Evgeny Tarasenko is CTO of Neoncorte Bio» → **merge**, не новый fact.

**Сценарий D — противоречие:**  
«Vasya works at CompanyX» vs «Vasya never worked at CompanyX» → invalidation + flag `conflict` в ingest report (не silent merge).

### 5.3. Temporal query (read path)

Search filter: `as_of: datetime` — возвращать только факты где:

```
(valid_at IS NULL OR valid_at <= as_of)
AND (invalid_at IS NULL OR invalid_at > as_of)
AND expired_at IS NULL
```

**Не путать с `SearchFilters.reference_time_range` (§7.2):** фильтр по **`Document.reference_time`** (document anchor) через pre-filter §8.3 — доступен с Step 8; не проверяет `valid_at`/`invalid_at` на рёбрах.

---

## 6. Pipeline ingestion

### 6.1. Обзор

```
add_document(tenant_id, content, content_type, metadata, reference_time?, …)
  │
  ├─ 0. Acquire tenant ingest lock (fail → TenantIngestBusyError)
  ├─ 1. Validate tenant_id (required, non-empty)
  ├─ 2. Normalize & hash content
  ├─ 3. Idempotency check (tenant_id + content_hash + idempotency_key)
  ├─ 4. Default chunker on normalized content (always ≥ 1 chunk; §6.3)
  │     → build HAS_CHUNK + NEXT_CHUNK chain (if count > 1)
  ├─ 5. For each chunk (**sequential**, §2.3):
  │     ├─ 5a. Extract entities (name, summary) — LLM + validate (§6.4.1, §6.5)
  │     ├─ 5b. Dedup & classify entities — candidates + LLM + validate → target set (§6.4.2)
  │     ├─ 5c. Extract facts (fact, source, target) — LLM + validate (§6.4.3, §6.5)
  │     ├─ 5d. Dedup & classify facts — candidates + LLM + validate → target set (§6.4.4)
  │     ├─ 5e. Temporal resolve (succession invalidation, §5.2) — **Step 11+** (optional, eval-driven; не near-term pipeline)
  │     └─ 5f. **Single Neo4j transaction:** persist entities/facts/changes + embed + MENTIONS
  └─ 6. Commit (Document + все writes ingest), release lock, return IngestReport
```

**Atomic ingest:** шаг 6 — единственная точка, где Document появляется в графе (или вся транзакция откатывается). Нет промежуточных состояний Document в Neo4j.

**Ключевое отличие от Graphiti:** нет фазы «собрать все facts документа → dedup batch → persist». Каждый chunk **сразу** сливается с уже существующим графом tenant.

### 6.2. Нормализация входа

**Markdown:** collapse whitespace, normalize unicode, strip trailing spaces, preserve headings for chunk boundaries.

**JSON:** алгоритмический **flatten** в YAML-like текст с отступами (без LLM) → единый extract prompt на chunk. Native JSONPath / schema mapping **не планируем** — один путь для произвольного JSON.

**Почему отступы, а не dot-path:** иерархия видна визуально; LLM лучше читает вложенность; тот же алгоритмический шаг, без усложнения pipeline.

**Правила flatten (детерминированно, canonical):**

- Формат — подмножество YAML: `key: value`, вложенность через **2 пробела** на уровень, массивы через `- item`.
- Ключи объекта на каждом уровне сортируются lexicographically.
- Вложенный object → ключ, затем дочерние строки с отступом.
- Массив scalars → `key:` + строки `- value` с отступом +2.
- Массив objects → `key:` + для каждого элемента строка `-`, поля объекта с отступом +2 (и +2 на каждый уровень вложенности).
- Скаляры: string без кавычек если не нужны (простые значения); number/bool как в JSON; `null` → `null`.
- Многострочные string — implementation detail (v1: escape/newline replace или quoted scalar); главное — стабильный hash.

Плоский объект:

```json
{"company": "Acme", "role": "CTO"}
```
→
```
company: Acme
role: CTO
```

Вложенные объекты и массивы:

```json
{
  "company": "Acme",
  "role": "CTO",
  "address": {"city": "London", "country": "UK"},
  "skills": ["Python", "Neo4j"],
  "reports": [
    {"name": "Alice", "title": "Engineer"},
    {"name": "Bob", "title": "Designer"}
  ]
}
```
→
```
address:
  city: London
  country: UK
company: Acme
reports:
  - name: Alice
    title: Engineer
  - name: Bob
    title: Designer
role: CTO
skills:
  - Python
  - Neo4j
```

**Hash:** SHA-256 от canonical flattened text (фиксированные отступы, sorted keys, LF line endings).

### 6.3. Chunking

**Правило:** после chunking у document **всегда** `chunk_count ≥ 1`. Короткий текст → один chunk с полным body.

**Вход:** caller передаёт только **`content`** (полный текст документа). Нарезка — **внутренний default chunker** на normalized text (§6.2); pre-chunked списки fragments снаружи **не принимаются**.

**Validation:** пустой `content` после normalize → `AgentMemValidationError`; chunker, вернувший 0 non-empty fragments → та же ошибка.

| Параметр | Default | Логика |
|----------|---------|--------|
| `max_chunk_tokens` | 2000 | Split по heading boundaries, затем по размеру |
| `min_chunk_tokens` | 200 | Не создавать micro-chunks при split |

**Overlap между chunks — не используем.** Соседние chunks не пересекаются; контекст на границе section теряется — сознательный trade-off (нет duplicate facts из overlap window).

**Оценка размера (transient, не в БД):** эвристика `len(text) // 4` in-memory для chunker. В Neo4j **не сохраняется**.

### 6.4. Per-chunk pipeline (четыре шага)

**Phase 1 (реализовано):** один combined LLM call (entities + facts) + exact dedup only — interim до **Step 7** (§13), когда steps 3–6 собираются в единый persist path.

**Целевой pipeline (Steps 3–7):** четыре последовательных LLM-шага per chunk; каждый = structured output → post-validation. Steps 3–6 — по одному шагу pipeline; Step 7 — wire + **одна Neo4j-транзакция** на chunk (§6.6.2).

**Short IDs:** uuid из графа и carry-over предыдущего chunk в prompt — как **short_id** (первая секция uuid, напр. `a1b2c3d4` из `a1b2c3d4-e5f6-…`). LLM ссылается только на short_id; mapper short_id ↔ full uuid строится до вызова и применяется к output до validation/persist.

**Carry-over между chunks одного document** (in-memory, не из Neo4j re-read):

| Переменная | Обновляется после | Передаётся в |
|------------|-------------------|--------------|
| `prev_chunk_entities` | шаг 2b (target entity set) | шаг 2a следующего chunk |
| `prev_chunk_facts` | шаг 2d (target fact set) | шаг 2c следующего chunk |

Первый chunk (`index=0`): carry-over пустой.

**Classify vs carry-through (2b, 2d):** LLM classify и candidate retrieval — **только** для items из output extract-шага (2a / 2c). Entities/facts из carry-over, **не** включённые в этот output, уже классифицированы; они входят в target set текущего chunk без повторного LLM. Пустой extract output → classify no-op (без LLM); target set = carry-over target set предыдущего chunk.

**Список predicates в prompt:**

| Шаг | Поведение |
|-----|-----------|
| **Fact classify (step 2d / Step 6)** | Все distinct predicates tenant'а (без cap) |
| **Step 9.1** | При превышении порога — **top-K по частоте** (tunable K) |

---

#### 6.4.1. Step 1 — Extract entities (name, summary)

**Input:** `chunk_text`; `prev_chunk_entities`: list `{short_id?, name, summary}` (пусто для `index=0`).

**LLM output:** JSON list `{name, summary}` — **только изменения**: новые entities; существующие из carry-over с изменённым name/summary. Unchanged **не** включать.

**Post-validation (§6.5):** name non-empty; summary non-empty, `len ≤ 300`; carry-over short_id MUST resolve; I7 — новые/изменённые поля обоснованы текстом **текущего** chunk (carry-over id — только для update существующих записей carry-over).

**Prompt policy:** новые entities — из текста текущего chunk; carry-over — для updates; no world knowledge; prefer full names; summary — контекст упоминания в chunk.

---

#### 6.4.2. Step 2 — Dedup & classify entities

**Scope:** LLM и candidate retrieval — **только** для entities из output step 1 (extract changes). Записи `prev_chunk_entities`, **не** попавшие в step 1 output, уже классифицированы на предыдущем chunk — в step 2 **не** участвуют.

**Input per item:** entity из step 1; **candidates** (§6.6.1): exact + alias + top-K vector; **entity_types** dict (soft vocabulary).

**LLM output:**

```python
class EntityClassification:
    action: Literal["insert", "update", "unchanged"]
    match_uuid: str | None      # short_id existing entity
    name: str
    summary: str
    entity_type: str | None
```

**Algorithmic resolution (per classified item):** `insert` → new node; `update` → patch matched; `unchanged` → duplicate graph entity, no write.

**Post-validation:** `insert` → `match_uuid` null; `update` → `match_uuid` resolves; merged name non-empty; invalid LLM → reject + warning (conservative: optional treat as insert — tunable).

**Target entity set** для step 3 (extract facts) = **carry-through** (`prev_chunk_entities` минус entities, затронутые step 1) **∪** результаты classify для каждого item step 1. Пустой step 1 output → target set = `prev_chunk_entities` без LLM.

---

#### 6.4.3. Step 3 — Extract facts (fact, source, target)

**Input:** `chunk_text`; full **target entity set** step 2; `prev_chunk_facts`; `reference_time` (document anchor; temporal LLM fields — **Step 11+** optional).

**LLM output:** JSON list `{fact, source, target}` — source/target = short_id или name из target set; новые + изменённые facts из carry-over.

**Unary facts:** `source == target`; predicate на step 4.

**Post-validation:** min length, endpoints ∈ target set (§6.5.1).

**Prompt policy:** новые facts — только из текста текущего chunk; carry-over — для updates; no world knowledge; unary self-loop для scalar attributes.

---

#### 6.4.4. Step 4 — Dedup & classify facts

**Scope:** LLM и candidate retrieval — **только** для facts из output step 3 (extract changes). Facts из carry-over, **не** попавшие в step 3 output, уже классифицированы — в step 4 **не** участвуют.

**Input per item:** fact из step 3 (uuids resolved); **candidates** (§6.6.1): `(source, target)` group + `fact_hash` + vector; predicate vocabulary (prefer reuse).

**LLM output:**

```python
class FactClassification:
    action: Literal["insert", "update", "unchanged"]
    match_uuid: str | None
    fact: str
    predicate: str              # SCREAMING_SNAKE_CASE
    valid_at: datetime | None   # Step 11+ (optional, eval-driven)
    invalid_at: datetime | None
```

**Resolution (per classified item):** insert/update/unchanged; semantic same → merge + union `source_chunk_uuids` (I5); succession invalidation — **Step 11+** optional (§5.2).

**Target fact set** для carry-over следующего chunk = **carry-through** (`prev_chunk_facts` минус facts, затронутые step 3) **∪** результаты classify для каждого item step 3. Пустой step 3 output → target set = `prev_chunk_facts` без LLM.

---

#### 6.4.5. Phase 1 interim models (combined extract)

```python
class ExtractedEntity:
    name: str
    entity_type: str | None
    summary: str
    mentions: list[str]  # Phase 1 only

class ExtractedFact:
    source_name: str
    target_name: str
    predicate: str
    fact: str
    valid_at: datetime | None
    invalid_at: datetime | None
    evidence: str | None  # Step 11+

class ExtractionResult:  # Phase 1 only
    entities: list[ExtractedEntity]
    facts: list[ExtractedFact]
```

**Phase 1 prompt policy (interim):** новые entities/facts — только из текста chunk; prefer full names; unary self-loop; predicates soft vocabulary.

### 6.5. Deterministic validation (без LLM)

Post-validation после **каждого** LLM-шага (§6.4.1–6.4.4). Rejected → `IngestReport.warnings`; не persist.

| Шаг | Scope |
|-----|-------|
| **Phase 1** | Structural gates на combined extract (§6.5.1) |
| **Step 11** | Eval-driven improvements (§6.5.2), incl. optional temporal |

#### 6.5.1. Structural gates

**Step 1 — entity extract:** name non-empty; summary non-empty, `len ≤ 300`; carry-over id valid.

**Step 2 — entity classify:** см. §6.4.2; reject orphan `match_uuid`.

**Step 3 — fact extract** (Phase 1 gates + target entity set):

1. **Min length:** `len(fact) < 10` → reject.
2. **Entity exists:** source/target ∈ target entity set step 2.

**Step 4 — fact classify:**

1. **Predicate format:** `upper()` → `^[A-Z][A-Z0-9_]*$`.
2. Endpoints valid uuids.
3. Reject duplicate `insert` if exact `fact_hash` in group.

**Phase 1 combined extract** (interim): все gates step 3 + step 4 predicate + entity summary gates; entity list = extracted entities (not target set).

**Explicitly out (до Step 11):** evidence substring; fact as verbatim substring of chunk.

#### 6.5.2. Eval-driven improvements (optional, Step 11)

Не блокер релиза. Включается по результатам **Step 10** (regression corpus), если eval показывает системные проблемы **или** явный запрос на темпоральность / search polish.

**Citation validation (anti-hallucination):**

1. Step 3: fact + verbatim quote(s).
2. Quote ⊆ normalized chunk.
3. Embedding proximity fact↔quotes ≥ threshold.
4. Fail → reject или warning.

**Fact candidate retrieval (dedup quality):**

- Token overlap fallback поверх vector search в `(source, target)` group — только если duplicate fact rate недопустим.

### 6.6. Candidate retrieval & persist

#### 6.6.1. Candidate retrieval

Общий read-path механизм для steps 2b и 2d (**без LLM**):

**Entities:** exact normalize → alias lookup (Neo4j) → unified entity retrieval (FTS + vector, §7; Step 8+) tenant-scoped; dedupe; cap K (e.g. 10). Отдельного in-memory alias cache **нет** — classify reuse read path search.

**Facts:** filter `(source_uuid, target_uuid)`; `fact_hash` exact short-circuit; иначе top-K fact embedding cosine; cap K per item (Step 6). Token overlap — optional, Step 11 (§6.5.2).

Candidates в classify prompt с short_id.

#### 6.6.2. Persist (single transaction per chunk)

После steps 2a–2d:

1. Begin Neo4j transaction
2. Entity inserts/updates (incl. `aliases`)
3. Fact inserts/updates; temporal invalidation (**Step 11+** optional)
4. Embeddings для new/changed names and facts
5. `MENTIONS` chunk ↔ entities
6. Commit

**Entity summary:** при update/insert — classified summary (max ~500 chars); **запрещено** concat без LLM consolidation. Summary merge — часть step 2 classify output, не отдельный call.

**Order:** entities before facts.

#### 6.6.3. Phase 1 interim (exact dedup only)

Combined extract; entity dedup by normalized name exact; fact by `fact_hash` exact; no vector classify; summary on exact merge = keep existing.

### 6.7. Embeddings

| Object | Text embedded |
|--------|---------------|
| Entity | `canonical_name` |
| Fact | `fact` (single line) |

**Chunk не embed'ится** — для keyword/literal retrieval достаточно fulltext на `Chunk.content`.

### 6.8. Idempotency

| Policy | Behavior |
|--------|----------|
| Same `tenant_id` + `content_hash` + same `idempotency_key` | Skip ingestion, return existing report |
| Same tenant, same content, different metadata | Re-ingest as new document (user choice via flag `force=true`) |
| Updated content (hash diff) | New document version; temporal invalidation where applicable |

---

## 7. Поиск (read path, без LLM)

**Единица выдачи — Chunk с текстом**, не Document. Document — контейнер metadata и фильтров.

**Три scope retrieval** (включаются через `search_scope`, §7.1):

| Scope | Keyword (FTS) | Vector | Назначение |
|-------|---------------|--------|------------|
| **`chunks`** | `Chunk.content` | — | Прямой поиск по исходному тексту |
| **`entities`** | `Entity.canonical_name`, `Entity.aliases`, `Entity.summary` (FTS — Phase 4) | `Entity.name_embedding` | Structured entity match |
| **`facts`** | `RELATES_TO.fact` (FTS — Phase 4) | `RELATES_TO.fact_embedding` | Structured fact match |

По умолчанию (`search_scope=None`) активны **все три** scope. Caller MAY сузить набор, например `search_scope=["entities", "facts"]` — без FTS по raw chunk text.

Chunk **не** имеет embedding: семантика captured в extracted facts; дублировать весь `content` в vector index избыточно и дорого.

### 7.1. Query API

```python
search(
    query: str,
    *,
    tenant_id: str,            # REQUIRED — все результаты только из этого tenant
    limit: int = 20,
    filters: SearchFilters | None = None,
    search_scope: list[Literal["chunks", "facts", "entities"]] | None = None,
    # None → все scope: chunks + facts + entities
    as_of: datetime | None = None,
    center_entity_uuid: str | None = None,  # optional graph bias (Phase 4)
    expand_adjacent_chunks: bool = False,   # при hit — включить NEXT_CHUNK neighbors в выдачу
    snippet_max_chars: int = 400,           # excerpt вокруг match; 0 = full content
) -> SearchResults
```

**`search_scope`:** опциональное ограничение каналов retrieval. `None` или опущен — эквивалент `["chunks", "facts", "entities"]`. Каждый scope выполняется **независимо**; результат — union соответствующих списков в `SearchResults` (§7.7). Пустой список → validation error.

### 7.2. SearchFilters

```python
class SearchFilters:
    # tenant_id передаётся отдельным required аргументом search(), не здесь

    # Document origin (first-class, §1.3)
    source_type: list[str] | None       # e.g. ["user_message", "agent_message"]
    source_actor: str | None

    # Document metadata — exact match по promoted metadata_{key} (Step 8+: str | int | float | bool)
    document_metadata: dict[str, str | int | float | bool] | None

    # Document anchor time (caller-provided at ingest; default ingested_at) — Step 8+
    reference_time_range: DateRange | None
    
    # Entity constraints
    entity_types: list[str] | None
    entity_uuids: list[str] | None
    
    # Fact constraints
    predicates: list[str] | None
    
    # Fact event-time (Step 11+; не путать с reference_time_range на Document)
    as_of: datetime | None
    valid_at_range: DateRange | None
    
    # Provenance
    document_uuids: list[str] | None
    chunk_uuids: list[str] | None

class DateRange:
    """Inclusive UTC bounds; хотя бы одна граница обязательна (§2.6)."""
    start: datetime | None = None   # Document.reference_time >= start (UTC+0)
    end: datetime | None = None     # Document.reference_time <= end (UTC+0)
```

**Document vs fact temporal filters:**

| Filter | Scope | Step | Семантика |
|--------|-------|------|-----------|
| `reference_time_range` | `Document.reference_time` | 8+ | Pre-filter по document anchor (UTC+0, §2.6); query-time join по provenance (§8.3) |
| `as_of`, `valid_at_range` | `RELATES_TO` event-time | 15+ | Активность facts на момент / в интервале (§5.3) |

**Tenant isolation:** API layer отклоняет запросы без `tenant_id`. Driver layer добавляет `tenant_id` во все Cypher-параметры; попытка передать `entity_uuid` из другого tenant → пустой результат (не error, unless explicit get by id).

**Metadata indexing:** при `add_document` пользователь может указать `index_keys: list[str]` — для этих ключей создаются Neo4j properties `metadata_{key}` на `Document` для быстрой фильтрации (§8.3).

**Применение filters в search:** если задан хотя бы один из `source_type`, `source_actor`, `document_metadata`, `document_uuids`, `chunk_uuids`, `reference_time_range` — **pre-filter** → множество разрешённых `chunk_uuid` (§8.3); retrieval (§7.3) работает только внутри этого scope. Пустой `allowed_chunk_uuids` → пустая выдача (без fallback на весь tenant).

### 7.3. Retrieval pipeline

**Effective scope:** `search_scope or ["chunks", "facts", "entities"]`.

```
0. Pre-filter (optional, Step 8+) → allowed_chunk_uuids from Document filters incl. reference_time_range (§8.3)

For each scope in effective scope (независимо):

  "chunks"  → FTS / BM25 на Chunk.content
  "entities"→ vector на Entity.name_embedding
              (+ FTS на canonical_name, aliases, summary — Phase 4)
  "facts"   → vector на RELATES_TO.fact_embedding
              (+ FTS на RELATES_TO.fact — Phase 4)

Phase 4 — full hybrid (§13):
  ├─ optional: 1-hop BFS from center_entity_uuid or top entity hits
  ├─ materialize: vector hit по fact/entity → Chunk.content через source_chunk_uuids / MENTIONS
  ├─ candidate pool (union; dedupe by chunk_uuid для ChunkHit)
  ├─ RRF rerank (k=60) across chunk-FTS / fact-FTS+vector / entity-FTS+vector rank lists
  └─ score cutoff → SearchResults (§7.7)

Phase 1 — simplified (§13): scope-каналы выполняются независимо; без materialize в chunks,
  без RRF, без graph hop; EntityHit / FactHit / ChunkHit возвращаются напрямую из своего канала.
```

**Правило (Phase 4+):** vector hit по fact/entity **materialize'ится** в chunk — подтягивается `Chunk.content` из provenance для `ChunkHit` и `FactHit.source_chunk`. Document как отдельная строка результата **не возвращается**.

**`search_scope=["chunks"]`:** только FTS по `Chunk.content`; списки `facts` / `entities` пусты.

### 7.4. Reranking (алгоритмический)

**Primary:** Reciprocal Rank Fusion (RRF) across BM25 rank and vector rank.

**Optional:** MMR для diversity (λ=0.7).

**No cross-encoder. No LLM.**

### 7.5. Cutoff policy

Отсечь результат если **любое**:

| Rule | Threshold (tunable) |
|------|---------------------|
| RRF score | `< min_rrf_score` (e.g. 0.01) |
| Relative to top-1 | `< top1_score * relative_cutoff` (e.g. 0.35) |
| Vector cosine | `< 0.55` (if only vector signal) |
| BM25 | `< min_bm25_normalized` |

После cutoff — hard cap `limit`.

### 7.6. Graph traversal role

Traversal **не** заменяет vector/BM25, а дополняет:

- 1-hop от top-K entity hits по query.
- Фильтр `as_of` на рёбрах.
- Edge weights = RRF score исходного fact.

Max expansion: 50 edges на query (prevent blow-up).

### 7.7. SearchResults

```python
class SourceCitation:
    """Document context для UI и фильтров; не отдельный hit в выдаче."""
    document_uuid: str
    document_title: str | None
    source_type: str            # file | user_message | agent_message | agent_document
    source_actor: str | None
    chunk_uuid: str
    chunk_index: int              # 0-based (matches Chunk.index)
    chunk_total: int              # matches Chunk.chunk_total
    label: str                    # formatted for UI (see below)

class ChunkHit:
    chunk_uuid: str
    content: str                  # full Chunk.content (if snippet_max_chars=0 or short chunk)
    snippet: str | None           # excerpt around BM25/semantic match; else None
    score: float
    matched_via: list[str]        # e.g. ["fulltext", "vector"] or ["fact_provenance"]
    citation: SourceCitation      # document metadata + part label

class EntitySummary:
    uuid: str
    canonical_name: str
    summary: str                  # Entity.summary (§6.4.2)
    entity_type: str | None

class EntityHit:
    entity: EntitySummary
    score: float

class FactHit:
    fact_uuid: str
    fact: str
    predicate: str
    source_entity: EntitySummary
    target_entity: EntitySummary
    valid_at: datetime | None
    invalid_at: datetime | None
    score: float
    source: SourceCitation        # → chunk; use with source chunk text in UI
    source_chunk: ChunkHit | None # populated when "facts" in scope и provenance materialize (Phase 4+)

class SearchResults:
    chunks: list[ChunkHit]         # PRIMARY — текст источника
    facts: list[FactHit]           # if "facts" in search_scope
    entities: list[EntityHit]      # if "entities" in search_scope
    total_candidates: int
    latency_ms: float
```

**`search_scope` и выдача:**

| `search_scope` | `chunks` | `facts` | `entities` | Retrieval (Phase 4) |
|------------------|----------|---------|------------|---------------------|
| `None` (default) | да | да | да | все каналы → RRF → materialize |
| `["chunks"]` | да | — | — | FTS `Chunk.content` only |
| `["facts"]` | — | да | — | vector (+ FTS) facts → provenance |
| `["entities"]` | — | — | да | vector (+ FTS incl. `summary`) entities → provenance |
| `["entities", "facts"]` | — | да | да | structured layer only |

При default scope клиент показывает **chunks с текстом** как primary UI; `facts` / `entities` — структурированное дополнение. Каждый `FactHit` дублирует provenance через `source` / опционально `source_chunk` (Phase 4+).

**Формат `SourceCitation.label` (default):**

| `source_type` | `label` pattern |
|---------------|-----------------|
| `file` | `{title ?? uuid}[, part {i+1} of {total}]` |
| `user_message` | `User {source_actor}[, part {i+1} of {total}]` |
| `agent_message` | `Agent {source_actor}[, part {i+1} of {total}]` |
| `agent_document` | `Agent {source_actor} document[, part {i+1} of {total}]` |

Если `chunk_total == 1` — suffix `part … of …` опускается при `citation_format="compact"`.

---

## 8. Метаданные документов

### 8.1. Произвольные metadata

```python
# File upload
add_document(
    tenant_id="acme",
    content="# Q3 Report\n...",
    content_type="markdown",
    source_type="file",
    title="Q3 Report",
    metadata={"source_url": "https://..."},
    index_keys=["source_url"],
)

# Single user turn (body = message text only, no "User:" prefix required)
add_document(
    tenant_id="acme",
    content="I'm looking for glycosylase optimization tools.",
    content_type="markdown",
    source_type="user_message",
    source_actor="alice",
    metadata={"session_id": "sess-42"},
    reference_time=...,
    index_keys=["session_id"],
)

# Agent reply
add_document(
    tenant_id="acme",
    content="Neoncorte Bio offers in-silico mutational scanning...",
    source_type="agent_message",
    source_actor="researcher",
    metadata={"session_id": "sess-42"},
    index_keys=["session_id"],
    ...
)
```

### 8.2. Фильтрация при поиске

```python
search(
    "glycosylase enzyme optimization",
    tenant_id="acme",
    filters=SearchFilters(
        source_type=["user_message", "agent_message"],
        document_metadata={"session_id": eq("sess-42")},
    ),
)

# Ограничить поиск документами за Q1 2024 (document anchor, не fact event-time)
search(
    "revenue forecast",
    tenant_id="acme",
    filters=SearchFilters(
        reference_time_range=DateRange(start=datetime(2024, 1, 1), end=datetime(2024, 3, 31, 23, 59)),
    ),
)
```

**Step 8 / v1:** exact match в `document_metadata` по promoted `metadata_{key}` для **примитивов** — `str`, `int`, `float`, `bool` (тип и значение должны совпадать с ingest через `index_keys`; nested values в filter не поддерживаются). **`reference_time_range`:** inclusive bounds на `Document.reference_time` (UTC+0, §2.6).  
**v1.1:** comparison / range operators (`>`, `<`, between) для number/datetime в `document_metadata`; `tags` CONTAINS через fulltext или array property.

### 8.3. Metadata и фильтрация (без копирования на fact)

**Почему metadata не копируется на `RELATES_TO`:**

| Причина | Пример |
|---------|--------|
| **Multi-provenance** | После dedup у fact несколько `source_chunk_uuids` из разных documents — какую metadata копировать? |
| **Drift** | Document metadata обновили / re-ingest — копии на рёбрах устарели бы |
| **Single source of truth** | `Document.metadata` + promoted `metadata_{key}` — одно место записи |

Facts **не хранят** `session_id` и т.п. на ребре. Фильтрация — **query-time join** по provenance chain.

**Цепочка (логическая):**

```
RELATES_TO.source_chunk_uuids[]
  → Chunk.document_uuid
  → Document (source_type, source_actor, reference_time, metadata, metadata_{index_keys})
```

**Pre-filter (основной механизм v1):**

1. По `SearchFilters` выбрать `Document`, удовлетворяющие `tenant_id` + `source_type` + `source_actor` + `document_metadata` (B-tree на `Document.metadata_*`) + **`reference_time_range`** (predicate на `Document.reference_time`: `>= start`, `<= end`, inclusive; хотя бы одна граница) + `document_uuids` / `chunk_uuids` (§7.2).
2. Собрать все `Chunk.uuid` этих documents (`HAS_CHUNK` + `NEXT_CHUNK` chain, или `Chunk.document_uuid IN …`).
3. Передать `allowed_chunk_uuids` в retrieval:
   - **`"chunks"` in scope:** FTS только по chunks из списка;
   - **`"facts"` in scope:** fact попадает в pool, если **хотя бы один** `source_chunk_uuid ∈ allowed_chunk_uuids`;
   - **`"entities"` in scope:** entity проходит filter по **OR**:
     - есть `MENTIONS` от `Chunk`, где `chunk_uuid ∈ allowed_chunk_uuids`, **или**
     - есть incident `RELATES_TO` (source/target), у которого в `source_chunk_uuids` есть хотя бы один `chunk_uuid ∈ allowed_chunk_uuids`.

**Семантика multi-provenance:** fact с `source_chunk_uuids: [A, B]` проходит filter `session_id=sess-42` или `reference_time_range`, если **любой** source chunk ведёт к document, удовлетворяющему условию (OR).
Для entities действует тот же принцип OR через provenance: entity возвращается, если она подтверждается **хотя бы одним** допустимым chunk по одному из путей выше.

**Cypher (pre-filter, conceptual):**

```cypher
MATCH (d:Document {tenant_id: $tenant_id})
WHERE d.source_type IN $source_types
  AND d.metadata_session_id = $session_id   // promoted via index_keys
  AND d.reference_time >= $reference_time_start   // optional, from reference_time_range
  AND d.reference_time <= $reference_time_end     // optional, inclusive
MATCH (c:Chunk {tenant_id: $tenant_id, document_uuid: d.uuid})
RETURN collect(DISTINCT c.uuid) AS allowed_chunk_uuids
```

**Cypher (fact hit + filter check):**

```cypher
MATCH (e1:Entity)-[r:RELATES_TO {tenant_id: $tenant_id}]->(e2:Entity)
WHERE r.uuid = $fact_uuid
UNWIND r.source_chunk_uuids AS chunk_uuid
MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})
MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
WHERE d.metadata_session_id = $session_id
RETURN r LIMIT 1
```

**Cypher (entity hit + filter check, OR semantics):**

```cypher
MATCH (e:Entity {tenant_id: $tenant_id})
WHERE e.uuid = $entity_uuid
  AND (
    EXISTS {
      MATCH (c:Chunk {tenant_id: $tenant_id})-[:MENTIONS]->(e)
      WHERE c.uuid IN $allowed_chunk_uuids
    }
    OR EXISTS {
      MATCH (e)-[r:RELATES_TO {tenant_id: $tenant_id}]-(:Entity)
      UNWIND r.source_chunk_uuids AS chunk_uuid
      WHERE chunk_uuid IN $allowed_chunk_uuids
    }
  )
RETURN e
```

**Производительность:** promoted keys (`index_keys`) на `Document` — для pre-filter без scan по map. Полный JSON `metadata` map на Document для read/display; фильтруемые ключи **дублируются** в `metadata_{key}` только на Document, не на fact/chunk.

**Chunk.metadata:** optional overrides; filter по document metadata использует parent `Document`, unless filter explicitly targets chunk-level keys (v1.1).

---

## 9. API (высокоуровневый)

### 9.1. Write

```python
class KnowledgeBase:
    async def add_document(
        self,
        content: str,
        *,
        tenant_id: str,        # REQUIRED
        content_type: Literal["markdown", "json"] = "markdown",
        source_type: Literal["file", "user_message", "agent_message", "agent_document"] = "file",
        source_actor: str | None = None,
        title: str | None = None,
        metadata: dict[str, Any] | None = None,
        index_keys: list[str] | None = None,
        reference_time: datetime | None = None,  # UTC+0; naive → UTC; default: now UTC (§2.6)
        idempotency_key: str | None = None,
        force: bool = False,
    ) -> IngestReport
    # Raises TenantIngestBusyError if another ingest is active for tenant_id

    async def get_document(self, tenant_id: str, uuid: str) -> Document
    async def delete_document(self, tenant_id: str, uuid: str) -> None
```

#### 9.1.1. `delete_document` — каскадное удаление

Hard delete document с каскадной очисткой связанных facts и orphan entities. **Не** soft invalidation (`expired_at`) — факт с единственным источником удаляется из графа.

**Вход:** `tenant_id`, `document_uuid`. Document MUST exist в scope tenant; иначе `NotFoundError`.

**Алгоритм** (порядок обязателен):

1. **Собрать chunks документа** — все `Chunk` с `document_uuid = document_uuid` (через `HAS_CHUNK` + `NEXT_CHUNK` chain или lookup по `Chunk.document_uuid`).
2. **Facts по provenance** — для каждого `RELATES_TO`, где `source_chunk_uuids` пересекается с UUID удаляемых chunks:
   - **Единственный источник** — все `source_chunk_uuids` принадлежат chunks этого document → **hard delete** ребра `RELATES_TO`.
   - **Multi-provenance** — хотя бы один chunk UUID из другого document → **удалить** UUID удаляемых chunks из `source_chunk_uuids`; ребро **оставить** (инвариант I1: массив непуст).
3. **MENTIONS** — удалить все `(Chunk)-[:MENTIONS]->(Entity)` для chunks документа.
4. **Orphan entities** — для каждой `Entity`, у которой в шаге 3 были удалены incident `MENTIONS`:
   - если **нет** оставшихся `MENTIONS` **и** **нет** incident `RELATES_TO` (source или target) → **hard delete** entity;
   - иначе → entity **оставить** (есть facts и/или mentions из других documents).
5. **Document + chunks** — hard delete всех chunks документа и самого `Document` (`DETACH DELETE`).

**Семантика multi-provenance:** fact с `source_chunk_uuids: [A, B]`, где A — chunk удаляемого document, B — другого → после delete остаётся `[B]`; fact по-прежнему активен и проходит metadata pre-filter через document B (§8.3).

**Phase 0 (interim):** только шаг 5 — Document + Chunks; facts, entities и `MENTIONS` не трогаются.

**Целевая фаза:** **Phase 1** — полный каскад §9.1.1 **обязателен** в той же фазе, что и persist facts/`MENTIONS` при `add_document` (иначе после ingest `delete_document` оставляет orphan facts в графе).

### 9.2. Read

```python
    async def search(self, query: str, *, tenant_id: str, **kwargs) -> SearchResults
    async def get_entity(
        self, tenant_id: str, uuid: str, *, as_of: datetime | None = None
    ) -> EntityWithFacts
    async def get_fact(self, tenant_id: str, uuid: str) -> FactWithProvenance
```

### 9.3. IngestReport

```python
class IngestReport:
    document_uuid: str
    entities_created: int
    entities_merged: int
    facts_created: int
    facts_merged: int
    facts_invalidated: int   # Step 11+ (optional, eval-driven)
    facts_rejected: int
    warnings: list[str]
    processing_time_ms: float
```

Возвращается **только при успешном** ingest. Hard failure → exception, не IngestReport. Поле **`status` не используется** — успех/ошибка определяются наличием Document в графе vs raised exception.

### 9.4. Errors (write path)

| Exception | When |
|-----------|------|
| `TenantIngestBusyError` | Второй `add_document` для того же `tenant_id`, пока первый не завершился |
| `ValidationError` | Invalid `source_type` / missing `source_actor` / failed fact validation |
| `TenantNotFoundError` | Optional: strict mode if tenant must be pre-registered |

---

## 10. LLM usage budget (write path)

| Step | Model tier | Calls per chunk |
|------|------------|-----------------|
| 1. Extract entities (name, summary) | Main (MiMo/DeepSeek) | 1 |
| 2. Classify entities (dedup) | Main or Small | 1 (batch per chunk) |
| 3. Extract facts (fact, source, target) | Main | 1 |
| 4. Classify facts (dedup) | Main or Small | 1 (batch per chunk) |

**Phase 1 interim:** 1 combined extract call; no classify steps.

**Target (Step 7 complete):** до 4 LLM calls per chunk; classify steps (2, 4) batch'ят items extract-шага в один call и **пропускают LLM**, если extract output пуст.

**Persist:** 0 LLM — одна Neo4j transaction после step 4.

---

## 11. Качество и eval (для плана разработки)

> **Стратегия тестирования:** [knowledge-base-testing-principles.md](./knowledge-base-testing-principles.md) — record/replay LLM и embeddings, unit + integration, regression corpus в fixtures; CI только replay, без live API.

### 11.1. Regression corpus (integration)

Набор **~10 реальных документов** в `tests/fixtures/documents/` + semantic expected YAML — deliverable **Step 10**. Покрывается **integration**-тестами (не отдельный test layer): record/replay LLM на этапах pipeline → unit; полный ingest + graph + search → integration.

**Workflow Step 10:** документы поставляет domain expert; exploratory ingest **по одному** в **реальную Neo4j** (dev/staging, не testcontainers); после каждого — анализ graph/search; по находкам — integration test + fixtures в CI.

Сценарии в корпусе:

- duplicate names (`Tarasenko` / `Evgeny Tarasenko`) + **summary update** via classify step 2 across chunks
- spelling variants (`Lin Gang` / `Lingang`)
- name order (`Dong Xiaohua` / `Xiaohua Dong`)
- temporal succession (job change)
- multi-chunk same document
- re-ingest same document (idempotency)
- **parallel `add_document` same tenant** → `TenantIngestBusyError` on second call
- cross-document **same entity**, no cross-document facts
- **tenant isolation** (tenant A entity/fact never visible in tenant B query)

### 11.2. Metrics

| Metric | Target v1 |
|--------|-----------|
| Duplicate fact rate | < 2% on regression corpus |
| Wrong endpoint rate | 0% (validator) |
| Cross-doc contamination | 0% on regression corpus |
| Idempotent re-ingest | 100% same graph |
| Search P@5 (corpus queries) | > 80% |
| Search p95 latency (no LLM) | < 200ms local Neo4j |

### 11.3. Regression gates

**Optional (Step 11):** CI блокирует merge если metrics по integration corpus degrade. Step 10 использует метрики §11.2 для анализа и проектирования expected, без обязательных merge gates.

---

## 12. Отличия от Graphiti (summary table)

| Аспект | Graphiti | agentmem |
|--------|----------|-----|
| Unit of input | Episode (message/text/json) | Document → Chunk(s), extract always on Chunk |
| Extraction context | Previous episodes in edges | Текст текущего chunk + carry-over target set prior chunk **same document** (I7) |
| Validation | Name in entity list | Phase 1: structural gates; Step 11: + citation/vector anti-hallucination |
| Node dedup | MinHash + LLM | Candidate retrieval + LLM classify (§6.4.2) |
| Edge dedup | Exact + per-edge LLM | Candidate retrieval + LLM classify (§6.4.4) |
| Self-edges | Allowed in combined mode | Unary facts via self-loop; binary requires distinct endpoints |
| Summary | Concat edge facts / append per ingest | Extract per chunk; consolidate on classify update (§6.4.2) |
| Search rerank | Often cross-encoder | RRF + cutoff; **`search_scope`** — Chunk FTS + entity/fact vector (+ FTS incl. `summary` in Step 8) → ChunkHit |
| Backends | 4 graph DBs | Neo4j only |
| Metadata filter | Partial | First-class `index_keys` |
| Multi-tenancy | `group_id` / database clone | Mandatory `tenant_id` on all nodes/edges/queries |
| Chunk linking | N/A (episodes as flat list) | `HAS_CHUNK` + `NEXT_CHUNK` chain |
| Domain | Agent memory bias | Domain-agnostic documents |
| Dialog provenance | LLM speaker extraction | Explicit `source_type` + `source_actor` |
| Thread grouping | Saga / NEXT_EPISODE graph | Client metadata + `index_keys` |
| Ingest concurrency | Unrestricted parallel episodes | **One document per tenant**; `TenantIngestBusyError` |

---

## 13. План разработки (outline)

> **Phase 0–1** — завершены. Дальнейшие шаги — **узкие deliverables** (одна задача на шаг), не широкие «фазы».

### [x] Phase 0 — Foundation
- Neo4j schema, migrations, tenant-scoped indices
- Document/Chunk/Entity/Fact models + CRUD (all with `tenant_id`)
- Tenant guard + **tenant ingest lock** on all `add_document` calls
- OpenAI-compatible LLM + embedder clients

### [x] Phase 1 — Ingestion MVP
- **Normalize:** Markdown (§6.2); JSON → YAML-like flatten (§6.2)
- **Chunking (minimal):** весь normalized текст → **один** Chunk (`index=0`, `chunk_total=1`); без split по размеру/заголовкам; `HAS_CHUNK` от Document
- **Ingest pipeline (interim):** combined extract + validate + exact dedup; persist per chunk; `MENTIONS`; extraction prompt — все distinct predicates tenant'а
- **`delete_document` cascade (§9.1.1):** hard delete facts (sole source) / trim `source_chunk_uuids` (multi-provenance); remove chunk `MENTIONS`; delete orphan entities; then Document + Chunks
- **Search:** `search_scope` (default — все каналы); независимо per scope: FTS `chunks` / vector `entities` / vector `facts`; без provenance hop, без rerank (Step 8)

---

### [x] Step 2 — Full chunking
- Default chunker: split по heading/size (§6.3, no overlap)
- Multi-chunk → `NEXT_CHUNK` chain
- `chunk_total` / `index` на всех chunks; integration test multi-chunk document

### [x] Step 3 — Pipeline step 1: extract entities
- LLM call: `{name, summary}` + carry-over `prev_chunk_entities`
- Post-validation (§6.4.1, §6.5.1)
- Short ID mapper (uuid ↔ prompt id)
- Record/replay fixtures для нового prompt

### [x] Step 4 — Pipeline step 2: classify entities
- Candidate retrieval (§6.6.1): exact + alias + vector top-K
- LLM classify: `insert` | `update` | `unchanged` + `entity_type`
- Algorithmic target entity set; post-validation
- **Без persist** — wire-only или stub persist для unit tests

### [x] Step 5 — Pipeline step 3: extract facts
- LLM call: `{fact, source, target}` + full target entity set + `prev_chunk_facts`
- Post-validation (§6.5.1 step 3 gates)
- Record/replay fixtures

### [x] Step 6 — Pipeline step 4: classify facts
- Candidate retrieval для facts (§6.6.1)
- LLM classify: `insert` | `update` | `unchanged` + `predicate`
- Algorithmic target fact set; post-validation

### [x] Step 7 — Transactional persist refactor
- Заменить Phase 1 combined path на steps 3–6
- **Single Neo4j transaction** per chunk после всех LLM steps (§6.6.2)
- Carry-over `prev_chunk_entities` / `prev_chunk_facts` между chunks
- Embeddings batch; `MENTIONS`; удалить interim combined extract

### [x] Step 8 — Search: FTS + hybrid baseline
- FTS на `Entity.canonical_name`, `aliases`, `summary`; `RELATES_TO.fact`
- Provenance materialize: entity/fact hits → `Chunk.content`
- Metadata pre-filter → `allowed_chunk_uuids` (§8.3), incl. **`reference_time_range`** на `Document.reference_time`
- **Unified entity retrieval:** `classify_entities` reuse тот же read path (exact + FTS + vector, §6.6.1); без отдельного in-memory alias cache

### [x] Step 9 — Search: RRF + cutoff + graph hop
- RRF rerank across scope channels
- Score cutoff tuning (§7.5)
- Optional 1-hop expansion from top entity hits
- `FactHit.source_chunk` populate

### [x] Step 9.1 - vocabulary prompt cap
- **Predicate prompt cap:** top-K by frequency when vocabulary exceeds threshold (§6.4)
- **Entity type prompt cap:** top-K by frequency when vocabulary exceeds threshold

### Step 10 — Regression corpus (pipeline + CI)

**Контекст:** после Step 8–9 candidate retrieval для classify reuse read path search (§6.6.1); качество entity/fact dedup зависит от FTS + vector + RRF.

**Deliverable:** полный regression corpus **~10 реальных документов** в CI (`tests/fixtures/documents/`, expected YAML, record/replay LLM, integration tests).

**Workflow (exploratory → CI):**

1. **Поставка корпуса** — ~10 реальных документов от domain expert / product owner.
2. **Exploratory ingest (не test DB):** по одному документу в **реальную Neo4j** (dev/staging), без изоляции testcontainers — накопительный эффект cross-document dedup и search виден сразу.
3. **Анализ после каждого документа:** entities/facts в графе, classify merge vs duplicate, search hits на типовых запросах; фиксация «хорошо / плохо».
4. **Фиксация в CI:** по итогам шага — integration test + fixtures на выявленный сценарий; повтор для следующего документа, пока корпус не закрыт.

**Покрытие корпуса (§11.1):** duplicate names, paraphrase facts, multi-chunk same document, spelling variants, cross-document same entity, tenant isolation, idempotent re-ingest, parallel ingest lock, …

**Метрики (§11.2):** используются при exploratory-анализе и при проектировании expected; blocking CI gates — **не** часть Step 10 (см. Step 11).

### Step 11 — Eval-driven improvements (optional)

> Не блокер релиза. Near-term pipeline после Step 7/10 — **без temporal LLM fields** (снижение риска деградации classify/extract). Стартует по результатам **Step 10** (regression corpus выявил системные проблемы), по профилированию, или по явному запросу.

**Eval metrics & CI gates:**

- Duplicate fact rate, P@5, latency gates (§11.2–11.3)
- Block merge on metric regression

**Production hardening:**

- Async job queue (optional wrapper around `add_document`)

**Search API polish:**

- `expand_adjacent_chunks` in search (NEXT_CHUNK neighbors)
- `center_entity_uuid` graph bias

**Pipeline & search quality:**

- **Citation validation (§6.5.2):** Step 3 prompt — fact + verbatim quotes; quote substring + vector proximity gates
- **Fact candidate retrieval:** token overlap fallback поверх vector (если duplicate fact rate недопустим)
- **Search read-path batching (Step 8 follow-up):** materialize и fact hydration — batch provenance/chunk loads и hydrate merged fact UUIDs через `UNWIND` Cypher вместо per-hit round-trips (`materialize.py`, `search_facts_hybrid`); снижает O(limit × scopes) graph calls на запрос; триггер — latency из Step 10 / профилирование hybrid search с materialize
- **Temporal extraction & invalidation (§5, отложено из near-term):**
  - `valid_at` / `invalid_at` (calendar day) в fact classify; `reference_time` anchor в extract prompt
  - Algorithmic **succession** invalidation (§5.2 сценарий B): same source + exact `predicate`, new target → `invalid_at` на старом; `IngestReport.facts_invalidated`
  - Temporal resolve (step 5e) перед persist; `as_of` в `search` / `get_entity`
  - Semantic contradiction **не** invalidate — parallel facts (см. draft feature spec)  

---

## 14. Открытые вопросы (для planning session)

**Решено:**

- **`agent_document`** — отдельный `source_type` для документов, создаваемых агентом (в т.ч. «добавить в память»); `source_actor` = **AGENTNAME** (обязателен, как у `agent_message`); привязки к конкретному tool нет (§1.3).
- **Predicate ontology** — свободный `SCREAMING_SNAKE_CASE`; при **fact classify** (step 2d) в prompt передаётся список уже использованных predicates tenant'а (read path, без LLM) с инструкцией **prefer reuse** при семантической эквивалентности; новый predicate допустим, если ни один существующий не подходит; whitelist/reject не применяется (§6.4–6.5). Temporal invalidation (§5.2) — по **exact** `predicate` string; synonym drift между predicates — out of scope v1.
- **Hard delete document** — каскад по §9.1.1: facts с единственным источником — hard delete; multi-provenance — вычесть chunk UUID из `source_chunk_uuids`; orphan entities (нет `MENTIONS` и нет incident facts) — hard delete; затем Document + Chunks. **Phase 0:** только Document + Chunks; **Phase 1:** полный каскад (deliverable ingest MVP).
- **Unary facts** — self-loop `RELATES_TO` (`source_entity_uuid == target_entity_uuid`), predicate = тип атрибута; без synthetic entity (§4.2, §6.4–6.5, I3).
- **JSON ingestion** — только алгоритмический flatten → YAML-like text → общий LLM extract на chunk (§6.2). JSONPath / per-schema deterministic mapping не делаем.
- **`search_scope`** — default `None` = все каналы; Phase 1 / до Step 8 — независимые каналы без materialize и rerank; Step 8–9 — full hybrid (§7).
- **Document / ingest lifecycle status** — **non-goal.** Document в графе = успешный ingest; hard failure → rollback + exception. Progress tracking — клиент.
- **Existing predicates в classify prompt** — Phase 1 combined extract / Step 6 fact classify: все distinct predicates; top-K cap — **Step 9.1** (§6.4).
- **Evidence / citation validation** — Phase 1 / Steps 3–10: structural gates only. **Step 11 (eval-driven):** fact + verbatim quotes (§6.5.2).
- **Temporal extraction & invalidation** — **отложено** из near-term pipeline (после Step 7 → Step 8 Search). Причина: дополнительные temporal инструкции в classify/extract повышают риск деградации базового 4-step pipeline. Deliverable — **Step 11** (optional, eval-driven); модель данных §5 сохранена; v1 ingest — `valid_at`/`invalid_at` null, без temporal resolve.
- **Ingest pipeline (post Phase 1)** — четыре LLM-шага per chunk (§6.4) + single transaction persist; carry-over entities/facts между chunks; short IDs в prompt; classify вместо gray-zone merge.
- **Pre-chunked `chunks[]` на ingest** — **non-goal.** Caller передаёт только `content`; нарезка — internal default chunker (§6.3). Параметр `chunks` в `add_document` не предусмотрен.

---

## 15. Глоссарий

| Term | Definition |
|------|------------|
| **Document** | Контейнер ingestion: metadata, hash; текст только на chunks; в графе только после успешного ingest |
| **Chunk** | Единственная единица текста и extraction; ≥ 1 на document; несёт `index` + `chunk_total` для citation |
| **Entity** | Canonical node; `summary` = consolidated description (§6.4.2) |
| **Fact** | Directed `RELATES_TO` edge with natural language assertion; unary facts — self-loop on one `Entity` |
| **Unary fact** | Attribute of a single entity, encoded as self-loop `(Entity)-[:RELATES_TO]->(Entity)`; e.g. `FOUNDED_IN` for «CompanyX founded in 2020» |
| **Provenance** | `source_chunk_uuids[]` on `RELATES_TO`; document via `Chunk.document_uuid` |
| **source_type** | Происхождение document: `file`, `user_message`, `agent_message`, `agent_document` |
| **source_actor** | USERNAME / AGENTNAME (обязателен для `user_message`, `agent_message`, `agent_document`) |
| **tenant_id** | Обязательный ключ изоляции; все данные и запросы scoped by tenant |
| **UTC datetime** | Все datetime в API и графе — UTC+0; naive `datetime` трактуется как UTC (§2.6) |
| **Tenant ingest lock** | Сериализация `add_document` per tenant; parallel ingest → `TenantIngestBusyError` |
| **Event time** | `valid_at` / `invalid_at` — when truth changed in the world |
| **Ingestion time** | `created_at` / `expired_at` — when KB learned / superseded |
| **Short ID** | Первая секция uuid для LLM prompt; remap на full uuid перед persist (§6.4) |
| **Carry-over** | In-memory target entities/facts предыдущего chunk внутри одного document (§6.4) |
| **Classify step** | LLM dedup/classify + algorithmic insert/update/unchanged (§6.4.2, §6.4.4) |

---

*Document version: 0.23 — Step 10: regression corpus workflow + CI (~10 docs); бывш. Steps 11–14 → Step 11 Eval-driven improvements (optional)*
