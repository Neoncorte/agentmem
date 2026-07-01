# Step 9 — Search: RRF + cutoff + graph hop

## Контекст

После Step 8 read path выполняет hybrid retrieval (FTS + vector) по entities и facts, metadata pre-filter, provenance materialize structured hits в `SearchResults.chunks`, и interim ranking внутри scope (сумма FTS + vector). Cross-scope объединение chunk-кандidатов, алгоритмический rerank, отсечение слабых hits и graph expansion **не** применяются; `FactHit.source_chunk` остаётся пустым.

Step 9 завершает Phase 4 ranking read path: **Reciprocal Rank Fusion (RRF)** между каналами и scope, **score cutoff** (§7.5), **опциональный 1-hop graph expansion** от top entity hits (§7.6), и populate **`FactHit.source_chunk`** для UI provenance. Primary выдача по-прежнему — **Chunk с текстом** (§7); structured hits — дополнение.

---

## Ограничения

**MUST** (обязательно)

### Общие правила read path

- Все требования Step 8, не переопределённые здесь, сохраняются: `tenant_id` (I8), read path **без LLM** (§2.4), параллельность с ingest, metadata pre-filter (§8.3), materialize provenance, unified entity retrieval для classify (§6.6.1).
- `search_scope`: `None` → `["chunks", "facts", "entities"]`; пустой список → validation error.

### Intra-scope RRF — entities и facts (§7.4)

- Hybrid merge FTS + vector для scope `entities` и `facts` SHALL использовать **RRF** (не сумму scores), с константой **k = 60**.
- Два rank list на scope: FTS (BM25) и vector (cosine), каждый отсортирован DESC по raw score канала.
- Итоговый **`score`** hit после merge — **RRF score**; `matched_via` по-прежнему отражает сработавшие каналы (`"fulltext"`, `"vector"`).
- Dedupe по `entity.uuid` / `fact_uuid` до расчёта RRF — один hit на ключ; rank в каждом канале определяется позицией после dedupe.
- Unified entity retrieval (classify) reuse'ит **тот же** hybrid path — intra-scope RRF применяется и там (modulo limit vs K).

### Cross-scope RRF — primary chunk pool (§7.3)

- Когда в effective scope **более одного** chunk-contributing канала, SHALL выполниться cross-scope RRF по **dedupe pool** `chunk_uuid` перед финальной выдачей `SearchResults.chunks`.
- Rank lists для RRF (k = 60), каждая — упорядоченный список `chunk_uuid` DESC по score канала **до** cross-scope merge:

| List | Источник ранжирования |
|------|------------------------|
| `chunk-fts` | Прямые FTS-hits по `Chunk.content` (если `"chunks"` in scope) |
| `entity-hybrid` | Materialized chunk на entity hit (если `"entities"` in scope); rank = позиция parent `EntityHit` после intra-scope RRF |
| `fact-hybrid` | Materialized chunk на fact hit (если `"facts"` in scope); rank = позиция parent `FactHit` после intra-scope RRF |
| `graph-hop` | Materialized chunk на fact, добавленный graph 1-hop (см. ниже); rank = порядок discovery с учётом edge weight |

- Chunk, присутствующий в нескольких lists, получает **сумму** RRF-вкладов `1/(k + rank)` по каждому list.
- Перед RRF: dedupe direct FTS + materialized (+ graph) по `chunk_uuid` — **union** `matched_via`; raw channel scores **не** пересчитываются из-за dedupe (как Step 8).
- После cross-scope RRF: **`ChunkHit.score`** = итоговый RRF score; sort DESC.
- Если активен **ровно один** chunk-contributing list (напр. `search_scope=["chunks"]`) — cross-scope RRF **не** выполняется; порядок и score берутся из единственного канала (с cutoff по правилам канала).

### Score cutoff (§7.5)

Step 9 использует **упрощённую** политику: без нормализации Lucene по длине query/документа и без отдельного absolute BM25 floor — raw FTS scores **не сопоставимы** между query и индексами; length norm уже внутри Lucene BM25.

**Два этапа (сначала channel gate, затем list cutoff):**

#### 1. Channel gate — до intra-scope RRF

| Канал | Правило |
|-------|---------|
| Vector | Hit **не попадает** в vector rank list, если cosine `< min_vector_score` (default **0.55**). |
| FTS | **Без** absolute порога на raw Lucene score; в list попадают все hits от Neo4j (до `limit` retrieval). |

#### 2. List cutoff — после ranking, per список `SearchResults`

На каждом списке (`chunks`, `entities`, `facts`) hit **исключается**, если **любое**:

| Правило | Когда | Порог (tunable default) |
|---------|-------|-------------------------|
| Absolute floor | `score` — **RRF** (entities, facts после intra-scope RRF; `chunks` после cross-scope RRF) | `< min_rrf_score` (e.g. **0.01**) |
| Relative to top-1 | Всегда, на финальном `score` списка | `< top1_score × relative_cutoff` (e.g. **0.35**) |

**Какой `score` на cutoff:**

| Список | Финальный `score` для cutoff |
|--------|------------------------------|
| `entities`, `facts` | Intra-scope RRF |
| `chunks` (default / multi-scope) | Cross-scope RRF |
| `chunks` (`search_scope=["chunks"]` only) | Raw Lucene FTS (cross-scope RRF не выполняется); **только relative** rule — `min_rrf_score` **не** применяется |

- Отдельные правила «vector-only» / «FTS-only» на финальном cutoff **не** нужны: weak vector отсекается на channel gate; weak FTS — relative cutoff на финальном score (FTS-only hit с одним каналом в RRF всё равно получает RRF score и режется relative).
- Cutoff **per list** — свой top-1 и свои пороги.
- После cutoff — hard cap **`limit`** на каждый непустой список в scope.
- **`total_candidates`** = сумма размеров списков **до** cutoff.

### Graph 1-hop expansion (§7.6)

- SHALL выполняться, когда `"entities"` in effective scope **и** effective seed count **> 0** (см. параметр ниже).
- **Seed entities:** первые **effective K** `EntityHit` после intra-scope RRF (до cutoff финальной выдачи entities), где **effective K = min(`graph_hop_seed_k`, `limit`)**. Seeds не могут превышать `limit`: entity вне финальной entity-выдачи не используется для graph hop.
- Traversal: **1-hop** по incident `RELATES_TO` от seed entities (source или target); direction — обе стороны ребра.
- Discovered facts добавляются в fact candidate pool **до** materialize; не заменяют vector/BM25 retrieval.
- **Edge weight** для ordering graph-discovered facts = RRF score fact-ребра, если fact уже был в hybrid pool; иначе — score seed `EntityHit`, породившего hop (deterministic tie-break).
- **Max expansion:** не более **25** `RELATES_TO` edges на один search-запрос (truncate по убыванию edge weight).
- Graph-discovered facts SHALL respect metadata pre-filter: fact включается только если **хотя бы один** `source_chunk_uuid ∈ allowed_chunk_uuids` (§8.3 OR-семантика); при активном pre-filter без qualifying provenance — fact пропускается.
- Materialized chunks из graph facts участвуют в cross-scope RRF через list `graph-hop`.
- Graph hop **не** выполняется, если `"entities"` **не** in scope.

### `FactHit.source_chunk` (§7.7)

- Когда `"facts"` in effective scope, каждый `FactHit` в финальной выдаче SHALL иметь **`source_chunk`** populated (не `None`).
- `source_chunk` — `ChunkHit` для **best provenance chunk** (те же правила, что Step 8 materialize: max FTS query↔content среди `source_chunk_uuids`, fallback — первый uuid).
- `source_chunk` SHALL содержать: `content` / `snippet` (по `snippet_max_chars`), `citation`, `matched_via` (вкл. `"fact_provenance"`); **`score`** на `source_chunk` MAY отличаться от parent `FactHit.score` (parent — intra-scope RRF fact; chunk — cross-scope RRF или channel score).
- `FactHit.source` (`SourceCitation`) сохраняется; `source_chunk` дублирует текст для UI, не заменяет citation.

### Параметры API и scope-поведение

- **`search(..., graph_hop_seed_k: int = 3)`** — сколько top entity hits использовать как seeds для 1-hop expansion. **Default: 3.**
- **`graph_hop_seed_k = 0`** → graph hop **не** выполняется (остальной Step 9 pipeline без изменений).
- **`graph_hop_seed_k < 0`** → validation error.
- **Effective seeds:** `min(graph_hop_seed_k, limit)`; при `limit = 0` → validation error (как для прочих параметров search).
- Пороги cutoff — tunable library defaults (не обязаны быть параметрами `search()` в Step 9).
- `center_entity_uuid`, `expand_adjacent_chunks` — без изменения поведения (stub / no-op до Step 13).
- `search_scope=["chunks"]`: только FTS; `entities` / `facts` пусты; materialize, graph hop, cross-scope RRF, `source_chunk` не применяются; channel gate не нужен (нет vector); list cutoff — **только relative** на raw Lucene score.
- `search_scope=["entities", "facts"]` (без `"chunks"`): hybrid + intra-scope RRF для structured; materialize в `chunks`; cross-scope RRF по entity-hybrid + fact-hybrid (+ graph-hop) lists; direct chunk-FTS list отсутствует.

**MUST NOT** (запрещено)

- LLM, cross-encoder reranker или иные модели на read path.
- MMR diversity rerank (§7.4 optional — не в Step 9).
- Фильтр `as_of` / event-time на `RELATES_TO` при graph traversal (Step 15).
- `center_entity_uuid` graph bias и `expand_adjacent_chunks` (Step 13).

**INVARIANTS**

- I8: все graph reads scoped by `tenant_id`.
- Chunk **не** embed'ится; semantic search только через entity/fact embeddings.
- Единица primary UI-выдачи — **Chunk с текстом**, не Document (§7).

---

## Сценарии

### Happy path — default scope, RRF поднимает multi-channel chunk
**Given** tenant: chunk C1 — сильный FTS по query; entity E1 materialize'ится в C2 — сильный vector; fact F1 materialize'ится в C2 — сильный FTS  
**When** `search("...", tenant_id=..., search_scope=None)`  
**Then** C2 получает RRF score выше, чем при single-channel ranking Step 8  
**And** `SearchResults.chunks` отсортирован DESC по RRF score  
**And** каждый `FactHit.source_chunk` populated  
**And** LLM не вызывается  

---

### Intra-scope RRF — entity с FTS и vector
**Given** entity с match в обоих каналах; сумма raw scores давала бы неверный порядок vs RRF  
**When** `search(..., search_scope=["entities"])`  
**Then** один `EntityHit`; `score` = RRF (не сумма FTS + vector)  
**And** `matched_via` = `["fulltext", "vector"]`  

---

### Cutoff — vector channel gate
**Given** entity с cosine **0.52** (ниже `min_vector_score`); другая entity с cosine **0.72**  
**When** search с `"entities"` in scope  
**Then** слабая entity **не** попадает в vector rank list и **не** может появиться в выдаче  
**And** сильная entity MAY быть в выдаче  

---

### Cutoff — relative to top-1 (RRF lists)
**Given** top hit с RRF score S; другой hit с score < S × relative_cutoff  
**When** default search  
**Then** слабый hit исключён из выдачи  
**And** top hit сохранён  

---

### Cutoff — absolute RRF floor
**Given** populated tenant; tail hits с RRF score ниже `min_rrf_score`  
**When** default search (entities / facts / multi-scope chunks)  
**Then** tail hits отсутствуют в соответствующих списках  
**And** `total_candidates` отражает pool **до** cutoff  

---

### Graph hop — fact через соседа top entity
**Given** entity E в top effective K по query; fact F на 1-hop `RELATES_TO` от E; F **не** в direct fact hybrid top  
**When** default search (`graph_hop_seed_k=3`, `limit=20`)  
**Then** F появляется в `SearchResults.facts` (если проходит cutoff и pre-filter)  
**And** materialized chunk F в `chunks` с `matched_via`, вкл. provenance от graph  
**And** не более 25 edges traversed  

---

### Graph hop — effective K ограничен limit
**Given** `limit=2`; entities E1, E2, E3 в hybrid ranking; fact F только у E3 (3-е место)  
**When** `search(..., limit=2, graph_hop_seed_k=3)`  
**Then** effective K = min(3, 2) = 2 — seeds только E1, E2  
**And** F через graph hop **не** добавляется  

---

### Graph hop — отключён через graph_hop_seed_k=0
**Given** entity E с incident facts, discoverable только через graph  
**When** `search(..., graph_hop_seed_k=0)`  
**Then** graph hop **не** выполняется  
**And** facts только из direct hybrid retrieval  

---

### Graph hop — pre-filter
**Given** graph fact F с provenance только из document, **не** проходящего metadata filter  
**When** search с активным pre-filter  
**Then** F **не** добавляется через graph hop  

---

### Graph hop cap — 25 edges
**Given** seed entity с >25 incident facts в tenant  
**When** default search  
**Then** expansion ограничен 25 edges с наивысшим edge weight  

---

### `FactHit.source_chunk` — текст и citation
**Given** fact F с `source_chunk_uuids=[C1, C2]`; C1 лучше по FTS query↔content  
**When** `search(..., search_scope=["facts"])`  
**Then** `FactHit.source_chunk.chunk_uuid = C1`  
**And** `source_chunk.content` / `snippet` populated  
**And** `source_chunk.citation` согласован с `FactHit.source`  

---

### search_scope=["chunks"] — без Step 9 extensions
**Given** populated tenant  
**When** `search(..., search_scope=["chunks"])`  
**Then** только FTS ranking; list cutoff — relative на raw Lucene score (без `min_rrf_score`)  
**And** cross-scope RRF, graph hop, materialize, `source_chunk` **не** применяются  
**And** `entities` / `facts` пусты  

---

### search_scope=["entities", "facts"] — cross-scope без direct FTS
**Given** tenant без сильного chunk FTS, но с entity/fact hybrid hits  
**When** search с `search_scope=["entities", "facts"]`  
**Then** `chunks` из materialize (+ graph); cross-scope RRF по entity-hybrid / fact-hybrid / graph-hop lists  
**And** direct chunk-FTS list не участвует  

---

### Classify reuse — intra-scope RRF
**Given** change name без exact match; hybrid entity retrieval  
**When** Step 4 classify candidate retrieval  
**Then** candidates = тот же hybrid path с intra-scope RRF, что `search_entities_hybrid` (modulo K vs limit)  

---

### Pre-filter + Step 9 pipeline
**Given** metadata filter сужает `allowed_chunk_uuids`  
**When** default search  
**Then** RRF и cutoff применяются только к hits, прошедшим pre-filter (Step 8 rules + graph hop filter)  

---

### Tenant isolation
**Given** graph hop от entity tenant A  
**When** search с `tenant_id=B`  
**Then** facts/entities tenant A **не** попадают в expansion  

---

### Parallel search during ingest
**Given** активный `add_document` (ingest lock)  
**When** concurrent search с Step 9 pipeline  
**Then** search успешно завершается  

---

## Вне scope

- `center_entity_uuid` graph bias, `expand_adjacent_chunks` (NEXT_CHUNK neighbors) — Step 13.
- MMR diversity rerank (§7.4 optional).
- Step 15: `as_of` / `valid_at_range` на facts, event-time filter при graph traversal, темпоральные поля на `RELATES_TO`.
- Constraint-фильтры на structured hits: `entity_types`, `entity_uuids`, `predicates` (отдельная итерация).
- Regression corpus / P@5 eval и CI metric gates (Steps 10, 14).
- Read-path batching / latency optimization (Step 15 follow-up).

## Открытые вопросы

Нет.
