# Phase 1 — Ingestion MVP

## Контекст

Phase 1 превращает **agentmem** из структурного фундамента (Phase 0) в работающий ingestion MVP: документ принимается, нормализуется, сохраняется как Document + один Chunk, из текста chunk'а извлекаются сущности и факты (LLM), проходят детерминированную валидацию, записываются в граф с exact dedup и связью `MENTIONS`. Удаление документа выполняет полный каскад по provenance. Read path получает базовый `search` с `search_scope` (по умолчанию — все каналы) без LLM.

Phase 1 намеренно узкая: один chunk на документ, dedup только по exact match (alias / `fact_hash`), без fuzzy resolve, без temporal invalidation. Поиск — упрощённый: каналы scope выполняются **независимо** (FTS по chunks / vector по entities / vector по facts), без provenance hop в chunks и без rerank (Phase 4).

Phase 0 (схема Neo4j, CRUD, tenant isolation, ingest lock, LLM/embedder clients) — предпосылка; поведение Phase 0, не противоречащее Phase 1, сохраняется.

---

## Ограничения

**MUST** (обязательно)

### Нормализация входа (§6.2)

- `add_document` SHALL принимать `content_type`: `markdown` или `json`.
- **Markdown:** collapse whitespace, normalize unicode, strip trailing spaces; заголовки сохраняются в тексте (для будущего chunking; в Phase 1 весь текст идёт в один chunk).
- **JSON:** детерминированный алгоритмический flatten в YAML-like текст — подмножество YAML (`key: value`, отступ 2 пробела на уровень, массивы через `- item`); ключи объектов на каждом уровне сортируются lexicographically; скаляры без лишних кавычек где возможно; `null` → `null`; стабильные LF line endings.
- **Content hash:** SHA-256 от canonical normalized текста (после normalize/flatten); записывается в `Document.content_hash`; уникален в пределах `(tenant_id, content_hash)`.

### Chunking (minimal)

- После normalize весь текст SHALL попадать в **ровно один** Chunk: `index = 0`, `chunk_total = 1`, `Document.chunk_count = 1`.
- SHALL создаваться ребро `HAS_CHUNK` от Document к единственному Chunk.
- Рёбер `NEXT_CHUNK` в Phase 1 **нет** (multi-chunk — Phase 2).
- Текст документа SHALL храниться только в `Chunk.content`; Document body не хранит.

### Ingest pipeline (`add_document`)

- `add_document` SHALL заменить Phase 0 stub: полный write path с persist Document + Chunk и per-chunk extraction.
- Порядок: захват tenant ingest lock → validation входа → normalize & hash → chunking (один chunk) → persist Document + Chunk + `HAS_CHUNK` → **последовательно** per chunk: extract → validate → resolve (exact only) → persist entities/facts/embeddings/`MENTIONS` → release lock → return report.
- **Atomic ingest:** Document в графе **только** после полного успешного pipeline. Наличие Document в tenant scope = ingest завершён успешно.
- **Hard failure** (ошибка LLM, Neo4j, необработанное исключение pipeline): откат **всех** graph writes этого вызова `add_document` (Document, Chunk, entities/facts/`MENTIONS`, созданные или изменённые только этим ingest) → исключение caller'у; **без** partial Document в базе.
- **Soft failure** (validation отклонил отдельные entities/facts): ingest **продолжается**; отклонённые items → `warnings` / `facts_rejected`; Document persist'ится.
- **Без lifecycle status:** `add_document` — синхронный вызов: **успех** → Document в графе + `IngestReport`; **ошибка** → rollback + исключение. Progress / UI — **ответственность клиента**; agentmem **не** хранит lifecycle status ни на Document, ни в IngestReport, **ни в какой фазе**.
- Document SHALL **не** иметь property lifecycle status (удаление поля из Phase 0 schema — часть Phase 1).
- Tenant ingest lock (инвариант **I9**) SHALL удерживаться на всём pipeline; второй concurrent `add_document` для того же `tenant_id` → `TenantIngestBusyError`.
- Каждый graph read/write SHALL быть scoped by `tenant_id` (инвариант **I8**).
- Extraction SHALL использовать **один LLM call на chunk**; контекст — **только текст текущего chunk** (инвариант **I7**); structured output: entities + facts + optional temporal hints + entity summaries (§6.4). Поле **`evidence` / цитаты не требуются** в Phase 1.
- **Deterministic validation (§6.5, Phase 1):** отфильтровывает invalid entities/facts до persist; отклонённые → warnings / `facts_rejected`. **Без** проверок привязки fact/evidence к substring chunk (Phase 6 — eval-driven, если понадобится).
  - **Fact — reject if:** endpoint-in-fact (I2); len(fact) < 10; `source_name` / `target_name` не в extracted entity list; predicate пустой после strip или normalized predicate не `SCREAMING_SNAKE_CASE` (`^[A-Z][A-Z0-9_]*$`). Перед проверкой SHALL применяться uppercase — lowercase snake_case от LLM (напр. `works_at` → `WORKS_AT`) допустим.
  - **Entity — reject if:** summary empty или len(summary) > 300.
- В prompt extraction SHALL передаваться **все** distinct `predicate` tenant'а (read из графа, без LLM) с инструкцией prefer reuse семантически эквивалентных; cold start — пустой список; **без** top-K cap (Phase 5); новый `SCREAMING_SNAKE_CASE` predicate допустим.
- **Resolve / dedup — exact only:** без fuzzy scoring, без gray-zone LLM, без LLM merge assist.
  - **Entity:** exact normalize (lowercase, collapse whitespace) → hit по `canonical_name` или элементу `aliases[]` в tenant → merge (union aliases, обновление `updated_at`); иначе — новая Entity.
  - **Fact:** после entity resolve — exact match по `(canonical_source, canonical_target, predicate, fact_hash)` в tenant → merge (union `source_chunk_uuids`); иначе — новое ребро `RELATES_TO`.
- При persist Fact SHALL соблюдаться инвариант **I1**: непустой `source_chunk_uuids`.
- Unary facts SHALL кодироваться self-loop `RELATES_TO` (`source == target`); binary facts — distinct endpoints (инвариант **I3**).
- SHALL persist `(Chunk)-[:MENTIONS]->(Entity)` для каждой entity, извлечённой из chunk и попавшей в граф (после validation/resolve).
- SHALL генерировать embeddings при ingest: `Entity.name_embedding` от `canonical_name`, `RELATES_TO.fact_embedding` от текста `fact` (§6.7); chunk не embed'ится.
- Новая entity: `summary` = extracted summary из chunk. При **exact merge** entity: `summary` остаётся **existing** (LLM summary merge — Phase 2).
- Document SHALL нести first-class provenance: `source_type`, `source_actor`; validation rules Phase 0 для message-типов сохраняются.
- При `add_document` caller MAY передать `metadata` и `index_keys`; для ключей из `index_keys` SHALL создаваться promoted properties `metadata_{key}` на Document для последующей фильтрации (persist write path; search pre-filter — Phase 4).
- SHALL возвращаться **IngestReport** только при **успешном** ingest (контракт Phase 1; расширение полей в следующих фазах по необходимости):
  - `document_uuid: str`
  - `entities_created: int`
  - `entities_merged: int`
  - `facts_created: int`
  - `facts_merged: int`
  - `facts_rejected: int` — facts, отклонённые validation gates (§6.5)
  - `warnings: list[str]` — в т.ч. отклонённые entities/facts с краткой причиной
  - `processing_time_ms: float`
  - Поля **`status`**, **`facts_invalidated`** (Phase 3) и прочие observability-счётчики (Phase 5) в Phase 1 **не** входят.

### `delete_document` — полный каскад (§9.1.1)

- SHALL реализовать целевой алгоритм §9.1.1 (не interim Phase 0).
- Document MUST exist в scope `tenant_id`; иначе `NotFoundError`.
- **Порядок обязателен:**
  1. Собрать все Chunk документа.
  2. Для каждого `RELATES_TO`, где `source_chunk_uuids` пересекается с UUID этих chunks: если все source chunks принадлежат удаляемому document → **hard delete** ребра; если multi-provenance → удалить UUID удаляемых chunks из массива, ребро оставить (массив MUST остаться непустым).
  3. Удалить все `MENTIONS` от chunks документа.
  4. Orphan entities: если после шага 3 у entity нет incident `MENTIONS` и нет incident `RELATES_TO` (source или target) → hard delete; иначе оставить.
  5. Hard delete всех chunks и Document.

### Basic search (read path)

- SHALL предоставлять `search(query, tenant_id, …)` **без LLM** на read path (§7.1).
- SHALL принимать опциональный **`search_scope`**: `list["chunks" | "facts" | "entities"] | None`.
  - `None` (default) → все три scope: `chunks`, `facts`, `entities`.
  - Непустой список → только указанные каналы; пустой список → validation error.
- Каналы выполняются **независимо** (Phase 1 — без fusion и без cross-scope side effects):
  - **`chunks` in scope** → FTS / BM25 по `Chunk.content` → `SearchResults.chunks`.
  - **`entities` in scope** → vector search по `Entity.name_embedding` → `SearchResults.entities`.
  - **`facts` in scope** → vector search по `RELATES_TO.fact_embedding` → `SearchResults.facts`.
- Phase 1: **без** provenance materialize (entity/fact hit → chunk text), **без** RRF rerank, **без** FTS по `Entity.canonical_name` / `aliases` / `summary` и `RELATES_TO.fact` (Phase 4).
- `tenant_id` обязателен; результаты MUST NOT включать данные другого tenant.
- `ChunkHit` SHALL содержать content/snippet и citation context (document title, source_type, source_actor, chunk index/total) — §7.7.

**MUST NOT** (запрещено)

- Split текста на несколько chunks по размеру или заголовкам; цепочка `NEXT_CHUNK` (Phase 2).
- Принимать pre-chunked `chunks[]` с несколькими элементами (Phase 2); в Phase 1 вход — единый `content`.
- Fuzzy entity/fact resolve, gray-zone LLM dedup, LLM entity summary merge (Phase 2).
- Temporal invalidation при конфликте predicates; применение `as_of` в search (Phase 3).
- Hybrid retrieval, RRF rerank, provenance materialize (entity/fact → chunks), FTS по entity/fact fields (`canonical_name`, `aliases`, `summary`, `RELATES_TO.fact`), metadata filters в search, 1-hop graph expansion (Phase 4).
- Idempotency skip по `content_hash` + `idempotency_key`, `force` re-ingest (Phase 5).
- Lifecycle status на Document, Chunk или IngestReport — **никогда** (non-goal продукта).
- Evidence / citation validation: substring match цитат в chunk, vector proximity fact↔quotes (Phase 6 — eval-driven).
- LLM на read path (search, get_entity enrichment).
- Cross-tenant dedup или visibility.
- Парсинг dialog turn prefixes из текста.
- Копирование document metadata на `RELATES_TO`.

**INVARIANTS** (инварианты)

- **I1:** у каждого `RELATES_TO` непустой `source_chunk_uuids`.
- **I2:** endpoints факта упоминаются в тексте `fact` (после validation gates).
- **I3:** unary — self-loop; binary — distinct endpoints.
- **I7:** extract только из текущего chunk.
- **I8:** все узлы и Fact-рёбра scoped by `tenant_id`.
- **I9:** не более одного активного `add_document` per `tenant_id` в одном процессе.
- После успешного ingest: ровно один Chunk на document, `index = 0`, `chunk_total = 1`, `HAS_CHUNK` без `NEXT_CHUNK`.
- `Document.content_hash` уникален в пределах tenant.
- После `delete_document` не остаётся orphan facts, чей единственный provenance был в удалённом document; multi-provenance facts сохраняют непустой `source_chunk_uuids`.

---

## Сценарии

### Нормализация Markdown
**Given** входной Markdown с лишними пробелами, mixed unicode и trailing spaces  
**When** вызывается `add_document` с `content_type=markdown`  
**Then** текст нормализован по правилам §6.2  
**And** `content_hash` вычислен от canonical normalized текста  
**And** normalized текст сохранён в единственном Chunk  

---

### Нормализация JSON → YAML-like flatten
**Given** JSON с вложенными объектами и массивами  
**When** вызывается `add_document` с `content_type=json`  
**Then** content преобразован в детерминированный YAML-like текст (sorted keys, 2-space indent, `- item` для массивов)  
**And** один и тот же JSON всегда даёт один и тот же canonical текст и hash  
**And** flatten текст попадает в единственный Chunk  

---

### Single-chunk persist
**Given** normalized текст произвольной длины  
**When** завершается chunking в `add_document`  
**Then** создан один Chunk с `index=0`, `chunk_total=1`  
**And** `Document.chunk_count = 1`  
**And** есть `HAS_CHUNK` от Document к Chunk  
**And** рёбер `NEXT_CHUNK` нет  

---

### Полный ingest — happy path
**Given** валидный tenant, Markdown с извлекаемыми entities/facts, пустой граф tenant  
**When** вызывается `add_document`  
**Then** Document и Chunk persist'ены  
**And** LLM extraction выполнен ровно один раз на chunk  
**And** прошедшие validation entities и facts записаны в граф с embeddings  
**And** для каждой persist entity создано `MENTIONS` от Chunk  
**And** возвращён IngestReport с `document_uuid` и ненулевыми счётчиками created  

---

### Hard failure — rollback, Document не остаётся
**Given** ingest прерван hard failure (например Neo4j write error после частичного persist)  
**When** pipeline завершается с ошибкой  
**Then** caller получает исключение (не IngestReport)  
**And** Document этого ingest **отсутствует** в графе  
**And** Chunk, entities/facts и `MENTIONS`, созданные **только** этим ingest, откатаны  
**And** ingest lock освобождён  

---

### Validation отклоняет invalid fact (structural gates)
**Given** chunk и LLM вернул fact с `predicate: "works at"` (после uppercase — `WORKS AT`, не `SCREAMING_SNAKE_CASE`)  
**When** выполняется validate gate  
**Then** fact не persist'ится  
**And** `facts_rejected` увеличен и warning в IngestReport  
**And** остальные valid facts/entities из того же chunk MAY быть persist'ены  
**And** paraphrase fact без дословной цитаты в chunk **не** отклоняется только по этому основанию (Phase 1)  

---

### Exact dedup entity — alias hit
**Given** в графе tenant уже есть Entity `canonical_name="Evgeny Tarasenko"`, `aliases=["Tarasenko"]`  
**When** ingest нового документа извлекает entity с именем «Tarasenko» (exact normalize match по alias)  
**Then** новая Entity не создаётся  
**And** aliases union обновлён при необходимости  
**And** IngestReport отражает entity merge  
**And** `MENTIONS` создан от нового Chunk к существующей Entity  

---

### Exact dedup fact — fact_hash match
**Given** в графе tenant Fact с `fact_hash` H и `source_chunk_uuids=[C1]`  
**When** ingest другого документа извлекает semantically identical fact с тем же H после normalize/hash  
**Then** новое ребро не создаётся  
**And** `source_chunk_uuids` содержит UUID нового chunk (union)  
**And** IngestReport отражает fact merge  

---

### Новая entity без exact match
**Given** пустой граф tenant  
**When** ingest извлекает entity «Acme Corp» без совпадения по canonical_name/aliases  
**Then** создана новая Entity с summary из extraction  
**And** `name_embedding` записан  

---

### Unary fact self-loop
**Given** extraction вернул fact с `source_name == target_name` (например founding year)  
**When** fact прошёл validation  
**Then** persist self-loop `RELATES_TO` на одной Entity  
**And** predicate в формате `SCREAMING_SNAKE_CASE`  

---

### Tenant ingest lock при полном pipeline
**Given** `add_document` in progress для tenant T (держит lock на extraction+persist)  
**When** второй `add_document` для tenant T до завершения первого  
**Then** `TenantIngestBusyError`  
**And** второй вызов не изменяет граф  

---

### Cross-tenant изоляция при ingest
**Given** entity/fact существуют только в tenant A  
**When** ingest в tenant B с похожим текстом  
**Then** создаются отдельные Entity/Fact в tenant B  
**And** dedup не использует данные tenant A  

---

### delete_document — sole-source fact
**Given** Document D с одним Chunk C; Fact F с `source_chunk_uuids=[C]` только из D  
**When** `delete_document(tenant_id, D.uuid)`  
**Then** F hard deleted  
**And** `MENTIONS` от C удалены  
**And** orphan entities без других mentions/facts удалены  
**And** Document D и Chunk C удалены  

---

### delete_document — multi-provenance fact
**Given** Fact F с `source_chunk_uuids=[C1, C2]`, где C1 — chunk документа D1, C2 — другого документа  
**When** `delete_document` для D1  
**Then** F сохранён с `source_chunk_uuids=[C2]`  
**And** entities, связанные только через C1 и без других facts, удалены; entities с facts через C2 — сохранены  

---

### delete_document — not found
**Given** несуществующий document uuid в tenant  
**When** `delete_document`  
**Then** `NotFoundError`  
**And** граф не изменён  

---

### Basic search — default scope (все каналы)
**Given** ingest документ с уникальным термином в тексте и связанными entity/fact  
**When** `search(query=…, tenant_id=…)` без `search_scope`  
**Then** выполняются FTS по chunks, vector по entities и vector по facts **независимо**  
**And** `SearchResults` MAY содержать hits во всех трёх списках  
**And** LLM не вызывается  

---

### Basic search — scope chunks only
**Given** ingest документ с текстом, содержащим уникальный термин  
**When** `search(query=термин, tenant_id=…, search_scope=["chunks"])`  
**Then** в результатах только `ChunkHit` с matching content/snippet  
**And** `facts` и `entities` пусты  
**And** citation содержит document metadata и chunk index/total  

---

### Basic search — scope entities / facts
**Given** ingest документ с entity «CompanyX» и fact про glycosylase optimization  
**When** `search(query=…, tenant_id=…, search_scope=["entities", "facts"])`  
**Then** vector hits в `EntityHit` / `FactHit` напрямую из своих индексов  
**And** FTS по `Chunk.content` не выполняется  
**And** provenance materialize в chunks **не** выполняется (Phase 4)  

---

### Basic search — пустой search_scope
**Given** любой query  
**When** `search(..., search_scope=[])`  
**Then** validation error до обращения к графу  

---

### Search без tenant_id
**Given** любой query  
**When** `search` без непустого `tenant_id`  
**Then** validation error до обращения к графу  

---

### Promoted metadata keys при ingest
**Given** `add_document` с `metadata={"session_id": "s-1"}` и `index_keys=["session_id"]`  
**When** ingest завершён  
**Then** на Document есть `metadata_session_id = "s-1"` для последующей фильтрации (search filter — Phase 4)  

---

### Document provenance validation
**Given** `source_type=user_message` без `source_actor`  
**When** `add_document`  
**Then** validation error до persist  
**And** Document не создан  

---

## Вне scope

- Multi-chunk default chunker, split по heading/size, `NEXT_CHUNK`, pre-chunked `chunks[]` (Phase 2).
- Fuzzy resolve, gray-zone LLM dedup, LLM entity summary merge (Phase 2).
- Temporal extraction semantics, invalidation on predicate conflict, `as_of` filter (Phase 3).
- Full hybrid: FTS по `Chunk.content`, `RELATES_TO.fact`, `Entity.canonical_name` / `aliases` / **`summary`** + vector + RRF; provenance materialize entity/fact → chunks; metadata pre-filter; graph 1-hop expansion; score cutoff tuning (Phase 4).
- Idempotency skip, `force` re-ingest, async job queue, полный regression corpus в CI, расширенная observability (Phase 5).
- `IngestReport.facts_invalidated` при temporal conflicts (Phase 3).
- Cross-encoder reranker, LLM в query path.
- JSONPath / per-schema deterministic mapping для JSON.
- Top-K cap списка predicates в extraction prompt (Phase 5).
- Evidence / citation anti-hallucination gates (Phase 6 — eval-driven).

---

## Решённые вопросы (бывшие открытые вопросы)

| Вопрос | Решение |
|--------|---------|
| Search API | **`search_scope`** вместо `search_mode`: default `None` = все каналы (`chunks`, `facts`, `entities`); опциональное сужение списка. Phase 1 — независимое выполнение каналов без materialize и rerank (§7.3, Phase 4). |
| IngestReport | **Phase 1 контракт (только успех):** `document_uuid`, `entities_created`, `entities_merged`, `facts_created`, `facts_merged`, `facts_rejected`, `warnings`, `processing_time_ms`. Hard failure → исключение. Расширение — по необходимости в следующих фазах. |
| Document lifecycle status | **Non-goal.** Document в графе = успешный ingest; hard failure → rollback + exception. Status/progress — только на стороне клиента; библиотека не хранит lifecycle status **ни в какой фазе**. Phase 1 убирает поле `status` из Document (артефакт Phase 0). |
| Existing predicates в prompt | **Phase 1:** все distinct `predicate` tenant'а (cold start — `[]`); без top-K cap. **Phase 5:** top-K по частоте при превышении порога (§6.4). |
| Evidence / citation validation | **Phase 1:** нет — fact не обязан быть substring chunk; `evidence` не требуется. **Phase 6 (eval-driven):** если regression покажет hallucinations — LLM возвращает fact + verbatim quotes; quotes ⊆ chunk; vector proximity fact↔quotes (§6.5). |
