# Step 8 — Search: FTS + hybrid baseline

## Контекст

После Steps 1–7 ingest pipeline полностью записывает entities, facts, `MENTIONS` и embeddings в Neo4j. Read path (`search`) на Phase 1 выполняет **независимые** scope-каналы: FTS только по `Chunk.content`; vector только по `Entity.name_embedding` и `RELATES_TO.fact_embedding`; metadata-фильтры и provenance materialize **не** применяются; entity classify (Step 4) reuse'ит vector-only `search_entities`.

Step 8 расширяет read path до **hybrid baseline**: keyword (FTS) + semantic (vector) для entities и facts, **materialize** structured hits в chunk-текст, **metadata pre-filter** по document provenance (§8.3), и **единый entity retrieval** для `search` и entity classify (§6.6.1). Cross-scope RRF, score cutoff и graph hop — Step 9.

---

## Ограничения

**MUST** (обязательно)

### Общие правила read path

- Все операции поиска scoped by `tenant_id` (I8); запрос без `tenant_id` → validation error.
- Read path **без LLM** (§2.4): только embed query, FTS/BM25, vector cosine, детерминированные merge/materialize.
- Search **разрешён** параллельно с ingest (ingest lock не берётся).
- `search_scope`: `None` → `["chunks", "facts", "entities"]`; пустой список → validation error; каждый scope выполняется **независимо** (§7.1).

### Metadata pre-filter (§8.3)

- Если в `SearchFilters` задан хотя бы один из: `source_type`, `source_actor`, `document_metadata`, `document_uuids`, `chunk_uuids`, `reference_time_range` — SHALL выполниться **pre-filter** → множество `allowed_chunk_uuids` в scope tenant.
- Pre-filter строится по цепочке `Document` → `Chunk` (все chunks matching documents); metadata-условия — по promoted properties `metadata_{key}` на `Document` (ключи из `index_keys` при ingest).
- `document_metadata`: **exact match** по promoted `metadata_{key}` для **примитивных** значений — `str`, `int`, `float`, `bool` (тот же тип и значение, что записаны при ingest через `index_keys`; §8.2). Вложенные типы (`dict`, `list`) в filter → validation error. Отсутствующий promoted key на document → document не матчит условие.
- **`reference_time_range`** — фильтр по **`Document.reference_time`** (document anchor при ingest, не event-time на facts):
  - Поле `SearchFilters.reference_time_range: DateRange | None`; `DateRange` — опциональные границы `start`, `end` (timezone-aware `datetime`).
  - Должна быть задана **хотя бы одна** граница; обе `None` → validation error.
  - Семантика: `start` inclusive (`reference_time >= start`), `end` inclusive (`reference_time <= end`); открытый интервал с одной границей допустим.
  - Сравнение по значению на `Document`, без lookup на `RELATES_TO`; multi-provenance OR — как для остальных pre-filter полей (§8.3).
- Пустой `allowed_chunk_uuids` после pre-filter → **пустая** выдача по всем активным scope (не fallback на весь tenant).
- Pre-filter **не** копирует metadata на facts/entities; фильтрация — query-time по provenance (§8.3).

**Применение `allowed_chunk_uuids` по scope:**

| Scope | Правило |
|-------|---------|
| `chunks` | FTS только по chunks из `allowed_chunk_uuids` |
| `facts` | Fact попадает в pool, если **хотя бы один** `source_chunk_uuid ∈ allowed_chunk_uuids` |
| `entities` | Entity проходит filter по **OR**: `MENTIONS` от allowed chunk **или** incident `RELATES_TO` с `source_chunk_uuids`, пересекающимся с allowed set |

**Multi-provenance (OR):** fact/entity с provenance из нескольких documents проходит filter, если **любой** source chunk ведёт к document, удовлетворяющему filter (§8.3).

### Scope `chunks`

- Keyword retrieval по fulltext index на `Chunk.content` (как Phase 1).
- При активном pre-filter — только chunks из `allowed_chunk_uuids`.
- `ChunkHit` SHALL содержать `content` / `snippet`, `score`, `matched_via` (вкл. `"fulltext"`), `citation` (`SourceCitation` с document context).

### Scope `entities` — hybrid baseline

- SHALL выполнять **оба** канала tenant-scoped:
  - **FTS** по `Entity.canonical_name`, `Entity.aliases`, `Entity.summary` (fulltext index `entity_search`);
  - **Vector** по `Entity.name_embedding` (cosine).
- Query embedding вычисляется **один раз** на search-запрос (если scope включает `entities` или `facts`).
- Результаты FTS и vector **объединяются** с dedupe по `entity.uuid`; hit MAY матчиться обоими каналами.
- **`score`** при merge каналов (interim до Step 9 RRF): **сумма** FTS score + vector cosine similarity; если сработал один канал — score этого канала. Тонкая настройка ranking — Step 9.
- Каждый `EntityHit` SHALL отражать сработавшие каналы в `matched_via` (аналогично chunk hits: `"fulltext"`, `"vector"`).
- При pre-filter — только entities, прошедшие §8.3 OR-семантику.
- Лимит `limit` применяется к итоговому списку scope **после** merge каналов (до cross-scope rerank).

### Scope `facts` — hybrid baseline

- SHALL выполнять **оба** канала tenant-scoped:
  - **FTS** по `RELATES_TO.fact` (fulltext index `fact_search`);
  - **Vector** по `RELATES_TO.fact_embedding`.
- Merge, dedupe по `fact_uuid`, `matched_via`, **`score`** (FTS + vector, sum — как entities), pre-filter по `source_chunk_uuids` — по тем же правилам, что для entities.
- `FactHit` SHALL содержать fact text, endpoints, `score`, `source` (`SourceCitation` минимум по первому provenance chunk).

### Provenance materialize (§7.3)

- Vector или FTS hit по **entity** или **fact** SHALL **materialize'иться** в **один** `ChunkHit` в `SearchResults.chunks` (полный `Chunk.content` или snippet по `snippet_max_chars`).
- **Entity hit → chunk:** provenance через `MENTIONS` **или** `source_chunk_uuids` incident `RELATES_TO`; при нескольких qualifying chunks — **один** «лучший»: наивысший FTS score query↔`Chunk.content`, fallback — первый chunk в provenance set.
- **Fact hit → chunk:** provenance через `source_chunk_uuids`; при нескольких — **один** «лучший» по тому же правилу (FTS query↔content, fallback — первый `source_chunk_uuid`).
- Materialized `ChunkHit.matched_via` SHALL включать `"entity_provenance"` или `"fact_provenance"` (допустимо вместе с `"fulltext"`, если тот же chunk также прямой FTS-hit).
- **`SearchResults.chunks`:** dedupe по `chunk_uuid` — один `ChunkHit` на uuid; при duplicate (direct FTS + materialized, или несколько structured hits) — **объединить** `matched_via`; score **не** пересчитывать из-за dedupe.
- Materialize выполняется **только** для scopes, включённых в `search_scope` (entity materialize — если `"entities"` in scope; fact — если `"facts"` in scope).
- `search_scope=["chunks"]` — **без** materialize из entity/fact; списки `entities` / `facts` пусты (§7.3).

### Unified entity retrieval (§6.6.1)

- Entity candidate retrieval в **classify entities** (Step 4 ingest path) SHALL reuse **тот же** unified read path, что и `search` scope `entities`:
  1. **Exact short-circuit:** normalized name → alias lookup (tenant-scoped); если найден — **единственный** candidate; FTS и vector **не** выполняются.
  2. **Иначе:** unified hybrid retrieval (FTS + vector) по тексту `change.name`; dedupe; cap **K** (как `ENTITY_CANDIDATE_K`, e.g. 10).
- Отдельного in-process alias cache **нет** — только Neo4j read path.
- Classify **не** вызывает параллельный vector-only или FTS-only кодpath, отличный от search.

### Параметры API, persist и контракт результатов

- `search(query, tenant_id=..., limit=..., filters=..., search_scope=..., snippet_max_chars=...)` — поведение `filters` **не** игнорируется (в отличие от Phase 1 placeholder).
- **Темпоральность отложена (Step 15)** — не тащить неиспользуемые поля и null-placeholder'ы:
  - **`RELATES_TO` (persist):** **не** создавать и **не** писать `valid_at`, `invalid_at`, `expired_at`, `reference_time` на fact edges до Step 15 (в т.ч. не как `null`; **не** копировать `Document.reference_time` на ребро).
  - **Даты на `Document` (near-term, без event-time на facts):**
    - `ingested_at` — момент записи документа в KB (системная);
    - `reference_time` — явно переданная caller'ом дата при `add_document` (anchor документа).
    Provenance для UI/audit — chain chunk → document; при необходимости даты — lookup на `Document`, не поля на `RELATES_TO`.
  - **Read API — убрать (fact event-time, Step 15):**
    - **`FactHit`:** `valid_at`, `invalid_at`
    - **`SearchFilters`:** `as_of`, `valid_at_range`
    - **`search()`:** параметр `as_of`
  - **Read API — добавить (document anchor, Step 8):**
    - **`SearchFilters.reference_time_range`** — pre-filter по `Document.reference_time` (см. § Metadata pre-filter).
- `SearchResults`: `chunks` (primary), `facts`, `entities`, `total_candidates`, `latency_ms`; `FactHit` — fact text, endpoints, `score`, `source` (`SourceCitation`); без темпоральных полей.

**MUST NOT** (запрещено)

- LLM, cross-encoder reranker или иные модели на read path.
- In-memory alias cache для entity resolution (отдельный от Neo4j).
- Копирование document metadata на `RELATES_TO` / `Entity` для фильтрации.
- Persist null или placeholder темпоральных полей на `RELATES_TO` (`valid_at`, `invalid_at`, `expired_at`, `reference_time`) до Step 15.
- Cross-scope RRF rerank и graph 1-hop expansion (Step 9).
- Score cutoff policy (§7.5) как обязательный gate результатов (Step 9).

**INVARIANTS**

- I8: все Cypher/read операции scoped by `tenant_id`.
- Chunk **не** embed'ится; semantic search только через entity/fact embeddings.
- Единица primary UI-выдачи — **Chunk с текстом**, не Document (§7).

---

## Сценарии

### Happy path — default scope, без filters
**Given** tenant с ingested documents: chunks, entities (с summary), facts с provenance  
**When** `search("Acme revenue", tenant_id=..., search_scope=None)`  
**Then** выполняются три scope: FTS `chunks`, hybrid `entities`, hybrid `facts`  
**And** `SearchResults.chunks` содержит прямые FTS-hits **и** materialized chunks из entity/fact hits  
**And** `SearchResults.entities` / `.facts` содержат structured hits с `matched_via`, отражающим каналы  
**And** LLM не вызывается  

---

### Hybrid entity scope — FTS и vector на одну entity
**Given** entity «Neoncorte Bio» с embedding, близким к query, и FTS-match по `summary`  
**When** search с `search_scope=["entities"]`  
**Then** один `EntityHit` с dedupe по uuid  
**And** `matched_via` содержит `"fulltext"` и `"vector"`  
**And** materialized `ChunkHit` по provenance entity в `chunks`  

---

### Hybrid fact scope — keyword match по fact text
**Given** fact «CompanyX was founded in 2020» без близкого vector match, но FTS-match по «founded»  
**When** search с `search_scope=["facts"]`  
**Then** `FactHit` в выдаче с `matched_via` вкл. `"fulltext"`  
**And** один materialized chunk из `source_chunk_uuids` в `chunks`  

---

### Metadata pre-filter — session_id
**Given** два documents: D1 (`metadata.session_id=sess-42`), D2 (`session_id=sess-99`); facts в обоих  
**When** `search(..., filters=SearchFilters(document_metadata={"session_id": "sess-42"}))`  
**Then** pre-filter → `allowed_chunk_uuids` только chunks D1  
**And** facts/entities/chunks из D2 **отсутствуют** в выдаче  
**And** fact с multi-provenance `[chunk_D1, chunk_D2]` **проходит** filter (OR через D1)  

---

### Metadata pre-filter — numeric metadata
**Given** D1 (`metadata.version=2`), D2 (`metadata.version=1`); оба с `index_keys=["version"]`; facts/entities в обоих  
**When** `search(..., filters=SearchFilters(document_metadata={"version": 2}))`  
**Then** pre-filter → только chunks D1  
**And** structured hits с provenance только из D2 **отсутствуют**  

---

### Pre-filter — source_type + source_actor
**Given** documents: `user_message` от alice, `agent_message` от researcher, оба про одну тему  
**When** `search(..., filters=SearchFilters(source_type=["user_message"], source_actor="alice"))`  
**Then** только chunks и structured hits с provenance из alice user messages  

---

### Pre-filter — reference_time_range
**Given** D1 с `reference_time=2024-01-15`, D2 с `reference_time=2024-06-01`; facts/entities в обоих  
**When** `search(..., filters=SearchFilters(reference_time_range=DateRange(start=2024-01-01, end=2024-03-31)))`  
**Then** pre-filter → только chunks D1  
**And** hits с provenance только из D1  
**And** fact с multi-provenance `[chunk_D1, chunk_D2]` **проходит** (OR через D1)  

---

### Pre-filter — пустой результат
**Given** tenant без documents с `metadata.session_id=missing`  
**When** search с filter `document_metadata={"session_id": "missing"}`  
**Then** `SearchResults.chunks`, `.facts`, `.entities` пусты  
**And** `total_candidates=0`  

---

### search_scope=["chunks"] — без structured layer
**Given** populated tenant graph  
**When** `search(..., search_scope=["chunks"])`  
**Then** только FTS по `Chunk.content`  
**And** `facts` и `entities` пусты  
**And** materialize из entity/fact **не** выполняется  

---

### Classify entity retrieval — exact short-circuit
**Given** entity в графе с normalized name match и aliases  
**When** Step 4 classify для change с тем же normalized name  
**Then** ровно один candidate из exact lookup  
**And** unified hybrid search **не** вызывается  

---

### Classify entity retrieval — reuse search path
**Given** change name без exact match; graph содержит семантически близкую entity и FTS-match по alias  
**When** Step 4 candidate retrieval  
**Then** candidates = результат unified hybrid entity retrieval (FTS + vector, dedupe, cap K)  
**And** тот же результат даёт `search` с тем же query text и `search_scope=["entities"]` (modulo limit/K)  

---

### Tenant isolation
**Given** одинаковые entity names в tenant A и tenant B  
**When** search / classify retrieval с `tenant_id=A`  
**Then** hits и candidates **только** из tenant A  

---

### Parallel search during ingest
**Given** активный `add_document` для tenant (ingest lock held)  
**When** concurrent `search` для того же tenant  
**Then** search **успешно** завершается  
**And** MAY видеть partially persisted state предыдущих chunks того же document (eventual consistency read)  

---

## Вне scope

- Step 9: cross-scope RRF rerank (k=60), score cutoff (§7.5), optional 1-hop graph expansion, populate `FactHit.source_chunk`; тонкая настройка ranking внутри scope (interim Step 8 — sum FTS + vector).
- `SearchFilters`: `entity_types`, `entity_uuids`, `predicates` — constraint-фильтры на structured hits (отдельная итерация или Step 9+).
- `center_entity_uuid`, `expand_adjacent_chunks` — без изменения поведения (no-op или stub до Step 14).
- Step 15: fact event-time (`valid_at` / `invalid_at` / `expired_at`, `reference_time` на `RELATES_TO`, `as_of` / `valid_at_range` в search, event-time invalidation). Document-level `reference_time_range` — **в Step 8**.
- Chunk-level metadata filters (v1.1, §8.3).
- `tags` CONTAINS; comparison / range operators (`>`, `<`, `>=`, `<=`, between) для `document_metadata` (v1.1, §8.2) — exact match по примитивам уже в Step 8.
- Regression corpus / P@5 eval (Step 10).
- Auto-creation B-tree индексов на новые `metadata_{key}` — implementation detail; требование Step 8: pre-filter **работает** для keys, переданных в `index_keys` при ingest.

## Открытые вопросы

Нет.
