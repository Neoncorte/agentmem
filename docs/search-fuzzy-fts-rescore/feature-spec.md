# Search: fuzzy FTS rescore, snippet alignment, unified read path

## Контекст

Read path hybrid search (§7) использует Neo4j fulltext (BM25/Lucene) как **candidate retrieval**, затем RRF между FTS- и vector-рангами, relative/absolute cutoff и эвристики для **snippet** вокруг совпадения query в `Chunk.content`. Raw Lucene score плохо сопоставим с человеческой релевантностью: чувствителен к длине документа, слабо прощает опечатки и перестановки слов; для `search_scope=["chunks"]` финальный score — вообще raw FTS без RRF, и cutoff опирается только на relative rule.

Обсуждённый подход: после Lucene-отбора top-N кандidатов **пересчитывать текстовую релевантность** через RapidFuzz `token_set_ratio` (нормализованный в [0, 1]), отсекать слабые hits по fuzzy-порогам, а для snippet в **`ChunkHit`** — находить координаты лучшего частичного совпадения через `partial_ratio_alignment` и строить excerpt с контекстом и многоточиями.

Параллельно read path должен иметь **одну точку входа** retrieval: публичный `search` и внутренние шаги pipeline (classify, entity extract hint) не должны обходить её отдельными scope-модулями или vector-only legacy API.

---

## Ограничения

**MUST** (обязательно)

### Общие (§2.4, I8)

- Read path **без LLM** и **без cross-encoder**; `tenant_id` обязателен на всех read/write; pre-filter (§8.3) и `search_scope` — как в §7.
- Сохраняются Step 8–9: hybrid FTS + vector по entities/facts, intra-scope RRF, cross-scope RRF для chunks, graph hop, channel gate vector (`min_vector_score`), materialize provenance, populate `FactHit.source_chunk` где применимо.

### Candidate retrieval (Neo4j FTS)

- Neo4j fulltext индексы остаются **единственным** механизмом **широкого** candidate retrieval по tenant (и pre-filter); полный перебор корпуса в памяти **не** допускается.
- Lucene возвращает не более **`limit`** hits на FTS-канал (как сейчас); **отдельного «расширенного» fetch** (multiplier, второй запрос «добрать» кандidатов) **нет**.
- Fuzzy rescore — **только rerank + gate/cutoff** по этому же набору (≤ `limit` строк); после отсечения в выдаче MAY быть **меньше** `limit` hits — нормально.

### Fuzzy rescore (RapidFuzz `token_set_ratio`)

- Для каждого FTS-кандidата вычисляется `fuzzy_score = token_set_ratio(query, candidate_text) / 100.0` в диапазоне **[0, 1]**.
- **`candidate_text`** — текст, по которому Lucene нашёл hit в данном scope:

| Scope / канал | Текст для fuzzy rescore |
|---------------|-------------------------|
| `chunks` | `Chunk.content` |
| `entities` (FTS-канал) | одна строка для fuzzy: **`canonical_name`**, затем **`aliases`**, затем **`qualifier`**, затем **`summary`** (разделители — на реализацию; пустые части пропускаются) |
| `facts` (FTS-канал) | `RELATES_TO.fact` |

- После rescore FTS-ранг **пересортировывается** по `fuzzy_score` DESC (не по raw Lucene score) **до** intra-scope RRF для entities/facts и **до** cross-scope RRF для прямых chunk FTS hits.
- **`ChunkHit.score`** (и structured hits после RRF): как в §7 — RRF в multi-scope; в **`search_scope=["chunks"]`** финальный `score` = **`fuzzy_score`**. Отдельных полей «fuzzy» / alignment metadata в моделях выдачи **нет** — только `score`, `snippet`, `content`.

### Cutoff нерелевантных (fuzzy + существующая политика)

- Единый порог **`min_fuzzy_score`** (library default **0.5**): channel gate FTS, absolute floor в chunks-only и provenance pick — **одна константа** на запрос.
- **`KnowledgeBase.search`** (и unified read path с тем же контрактом) SHALL принимать опциональный **`min_fuzzy_score: float | None = None`**: если caller не передал — используется library default; если передал — этот порог на данный вызов (channel gate, chunks-only absolute cutoff, provenance pick).
- Внутренний pipeline (classify, extract hint) MAY не пробрасывать параметр — тогда **defaults** библиотеки.
- Для **FTS-канала** (до RRF): hit **исключается из FTS rank list**, если `fuzzy_score < min_fuzzy_score`.
- **List cutoff** (§7.5, Step 9): сохраняются `min_rrf_score`, `relative_cutoff`, channel gate vector; **дополнительно** для списка, где доминирует FTS-only сигнал:

| Режим | Правило |
|-------|---------|
| `search_scope=["chunks"]` | Порядок и **`ChunkHit.score`** для cutoff = **`fuzzy_score`** (не raw Lucene); применяются **absolute** `min_fuzzy_score` (тот же порог, что channel gate) и **relative** `top1_fuzzy × relative_cutoff`; `min_rrf_score` **не** применяется. |
| Multi-scope, список `chunks` после cross-scope RRF | Без изменения: cutoff по **RRF score** (absolute + relative), как Step 9. |
| `entities`, `facts` | Cutoff по **RRF score**; слабый FTS уже отсечён на fuzzy channel gate. |

- После cutoff — hard cap `limit` per list; `total_candidates` — сумма размеров pool **до** cutoff (как Step 9).

### Snippet и цитата (RapidFuzz `partial_ratio_alignment`)

- Snippet **не** имеет отдельного порога релевантности: hit уже прошёл cutoff — для него **всегда** строится excerpt (если chunk длиннее `snippet_max_chars`).
- Для **`ChunkHit.snippet`** (и `FactHit.source_chunk.snippet` при materialize): при `snippet_max_chars > 0` и `len(content) > snippet_max_chars` SHALL определяться окно через **`partial_ratio_alignment(query, content)`** — `dest_start` / `dest_end` в **оригинальном** `content`.
- Окно: span alignment расширяется **контекстом** до `snippet_max_chars` суммарно; при обрезке по краям chunk — префикс/суффикс **`...`**.
- **`snippet = None`** только если `snippet_max_chars == 0` или chunk **не длиннее** `snippet_max_chars` (§7.7, полный `content` в hit).
- **`token_set_ratio` не используется** для координат snippet — только для rank/cutoff FTS (`min_fuzzy_score`).

### Provenance: выбор chunk среди нескольких

- При выборе «лучшего» provenance chunk из `source_chunk_uuids` / MENTIONS для materialize (entity/fact → chunk) SHALL использоваться **`fuzzy_score`** query против `Chunk.content` (тот же `token_set_ratio`), а не повторный Lucene query per UUID как единственный критерий.

### Unified read path

- **Единая точка входа** retrieval: одна async функция уровня search-сервиса (тот же модуль, что обслуживает `KnowledgeBase.search`), принимающая `query`, `tenant_id`, `search_scope`, `limit`, опциональные `filters`, embedder, graph session factory — и возвращающая `SearchResults` или типизированный подмножественный результат для внутренних вызовов **без дублирования Cypher**.
- `KnowledgeBase.search` SHALL делегировать только в эту точку входа.
- Pipeline steps **classify entities**, **classify facts**, **entity extract hint** SHALL получать candidates через **ту же** точку входа с явным `search_scope` и лимитами (не прямой импорт `search_entities_hybrid`, `search_facts_hybrid`, `search_chunks` и т.п. как публичного контракта pipeline).
- Публичные **legacy** vector-only API (`search_entities`, `search_facts` без hybrid) **удаляются**; тесты и docs не ссылаются на них как на поддерживаемый контракт.
- Unified entity retrieval для classify (§6.6.1) = тот же hybrid path (FTS fuzzy gate + vector gate + intra-scope RRF), что и search с `search_scope=["entities"]`, modulo `limit` / K и последующий classify-specific filter (exact, alias, cap K).
- **`similarity_score`** в classify prompt для entity/fact candidates остаётся **vector cosine** (`vector_score` на hit); fuzzy rescore **не** подменяет и **не** смешивается с этим полем — fuzzy влияет только на состав/ранг retrieval pool.

**INVARIANTS** (инварианты)

- I8: каждый graph read/write scoped by `tenant_id`.
- Read path: no LLM (§2.4).
- Chunk-first provenance: facts не дублируют document metadata на рёбрах; citation через `SourceCitation` (§7.7).

**MUST NOT**

- Запускать fuzzy rescore по всему tenant или всем chunks документа вне Lucene top-N для данного запроса.
- Использовать LLM или embedding **только** для пересчёта FTS rank или построения snippet.
- Возвращать отдельный hit типа Document в `SearchResults` (§7.3).

---

## Сценарии

### Chunk search — опечатка и длинный текст
**Given** tenant с chunk, где в тексте есть «красный порше с пробегом», а query «красный порш»  
**When** `search(query, tenant_id=…, search_scope=["chunks"])`  
**Then** chunk попадает в выдачу с высоким `fuzzy_score` (~0.9+)  
**And** `snippet` содержит фрагмент вокруг «красный порше», не наказан за длину всего chunk  

---

### Chunk-only — отсечение нерелевантного
**Given** Lucene вернул несколько chunks, один с `fuzzy_score` 0.2, top-1 с 0.85  
**When** `search_scope=["chunks"]`, `relative_cutoff=0.35`, `min_fuzzy_score=0.5`  
**Then** hit с 0.2 исключён (absolute и relative)  
**And** в `SearchResults.chunks` только hits с `score` (= fuzzy) ≥ порогов  

---

### Hybrid entities — FTS rank после fuzzy gate
**Given** entity A: высокий Lucene, низкий fuzzy; entity B: средний Lucene, высокий fuzzy  
**When** `search_scope=["entities"]` с vector hits выше `min_vector_score`  
**Then** FTS rank list для RRF упорядочен по fuzzy, A может отсутствовать в FTS list если ниже `min_fuzzy_score`  
**And** итоговый порядок entities определяется intra-scope RRF  

---

### Snippet — несколько вхождений, одно лучшее alignment
**Given** длинный chunk с двумя упоминаниями query; `partial_ratio_alignment` даёт лучший span в середине текста  
**When** `snippet_max_chars=400`  
**Then** `snippet` центрирован на span с max alignment score  
**And** границы обрезаны с `...` при необходимости  

---

### Classify reuse unified path
**Given** новое имя сущности при ingest  
**When** pipeline запрашивает entity candidates для classify  
**Then** retrieval идёт через unified read path с `search_scope=["entities"]` и tenant scope  
**And** поведение hybrid + fuzzy gate + RRF совпадает с тем же запросом через публичный `search` (modulo limit/K и classify filters)  

---

### Pre-filter пустой scope
**Given** `SearchFilters` дают пустой `allowed_chunk_uuids`  
**When** любой `search` / unified retrieval  
**Then** пустая выдача без fuzzy rescore по всему tenant  

---

### Legacy API недоступен
**Given** код или тест вызывает удалённый vector-only search API  
**When** сборка/импорт  
**Then** контракт отсутствует; используется только unified entry + hybrid scopes  

---

## Вне scope

- Cross-encoder rerank, MMR diversity (§7.4 optional).
- Замена Neo4j FTS индексов на in-memory индекс или внешний Elasticsearch.
- Подсветка HTML/markup внутри snippet (только plain text + `...`).
- Несколько непересекающихся snippet spans на один chunk (только **одно** лучшее alignment-окно).
- `expand_adjacent_chunks`, `center_entity_uuid`, temporal `as_of` (Step 11+ backlog).
- Изменение embedding-модели или vector index schema.
- Token overlap fallback для fact dedup (§6.5.2, Step 11).
