# Step 2 — Full chunking

## Контекст

Phase 1 сохраняет весь normalized текст документа в **один** Chunk (`index=0`, `chunk_total=1`) без split по заголовкам и размеру. Step 2 включает **default chunker** по §6.3: нарезка длинных документов на несколько непересекающихся фрагментов, корректные `index` / `chunk_total`, цепочку `NEXT_CHUNK`.

Chunking выполняется **один раз** на document после normalize; дальнейший per-chunk pipeline (extract → validate → resolve → persist) остаётся Phase 1 interim до Steps 3–7, но MUST обрабатывать **каждый** chunk документа **последовательно** (§2.3, §6.1).

---

## Ограничения

**MUST** (обязательно)

### Default chunker (§6.3 + референс `code_samples/chunker.py`)

- После chunking у document SHALL быть `chunk_count ≥ 1`. Пустой normalized текст → validation error до persist (не создавать Document).
- Короткий текст, помещающийся в один фрагмент → **один** Chunk с полным body; `index=0`, `chunk_total=1`.
- Default chunker SHALL нарезать Markdown **без overlap** между соседними chunks.
- Оценка размера — эвристика `len(text) // 4` in-memory; в Neo4j **не** сохраняется.
- Алгоритм default chunker — **многоуровневый**, как в `code_samples/chunker.py`:
  1. **Horizontal rules:** split по `\n---\n`; greedy-merge соседних секций до порога `hr_merge_max_tokens`.
  2. **Заголовки:** последовательный split H1 → H2 → H3 (`#` … `###`); header-only фрагменты приклеиваются к следующей секции; после каждого уровня — greedy-merge до `max_chunk_tokens`.
  3. **LLM fallback:** фрагменты, которые после шагов 1–2 всё ещё превышают `max_chunk_tokens`, отправляются в **дешёвую** LLM-модель; модель возвращает секции, разделённые `\n---\n`; при ошибке или невалидном ответе — один chunk с исходным текстом (ingest не блокируется).
- Каждый итоговый chunk SHALL быть ≤ `max_chunk_tokens` (оценка `len//4`), кроме единственного fallback-случая «LLM вернула один блок без separator».
- **Token budgets** (константы библиотеки; проверенные значения из референса):
  | Константа | Значение | Назначение |
  |-----------|----------|------------|
  | `max_chunk_tokens` | **1000** | верхняя граница итогового chunk; cap greedy-merge после header-split |
  | `hr_merge_max_tokens` | **500** | greedy-merge после split по horizontal rules |
  | `h1_split_threshold` | **900** | split по H1, если chunk больше порога |
  | `h2_split_threshold` | **700** | split по H2 |
  | `h3_split_threshold` | **600** | split по H3 |
- LLM fallback — **не** extraction: отдельный prompt «text splitter»; structured extraction pipeline (§6.4) запускается **после** chunking, per chunk; для splitter SHALL использоваться **`small_llm_model`**, не основная extraction-модель.
- Default chunker MAY быть `async` (LLM fallback); алгоритмические шаги 1–2 — pure functions без I/O.
- Нарезка **только** через default chunker от normalized `content`; caller **не** передаёт готовые фрагменты.

### Конфигурация LLM (`small_llm_model`)

- При создании `KnowledgeBase` caller SHALL задавать **две** модели в конфиге LLM-клиента (рядом с основной `model`):
  - **`model`** — extraction и прочие structured LLM-вызовы ingest (Phase 1 interim combined extract).
  - **`small_llm_model`** — **только** chunker LLM fallback (text splitter).
- `small_llm_model` MUST быть непустой строкой (идентификатор модели провайдера, тот же формат что `model`).
- Chunker MUST NOT вызывать основную `model` для split; extraction MUST NOT вызывать `small_llm_model`.
- Если алгоритмические шаги 1–2 уложили текст в лимит — **`small_llm_model` не вызывается** (короткие документы без LLM на chunking).

### `content_hash` (§6.2, до chunking)

- `content_hash` — идентификатор **целого документа**, не способа нарезки. Chunking на hash **не влияет**.
- Вычисление: `normalize_content(content)` → `compute_content_hash(normalized_text)` — **до** split default chunker'ом.
- Один и тот же normalized документ SHALL давать один и тот же hash независимо от числа chunks после split.
- Проверка дубликата по `(tenant_id, content_hash)` (уникальный индекс Phase 0) выполняется **до** chunking и extraction; при совпадении ingest не продолжается (Phase 1 — constraint error; Step 14 — skip / idempotency report).

### Graph model и связи (§4.2)

- На каждом Chunk SHALL быть `index` (0-based), `chunk_total` (одинаковый на всех chunks документа), `content`.
- `Document.chunk_count` SHALL равняться числу chunks и совпадать с `chunk_total` на каждом Chunk.
- **Инвариант:** множество `index` = `{0, …, chunk_total − 1}` без пропусков.
- `chunk_total` фиксируется **после** завершения chunking, **до** extraction первого chunk.
- **Single-chunk:** `HAS_CHUNK` от Document к единственному Chunk; рёбер `NEXT_CHUNK` **нет**.
- **Multi-chunk:** у Document SHALL быть ребро `HAS_CHUNK` к **каждому** Chunk документа; дополнительно — цепочка `NEXT_CHUNK` между соседними chunks для упорядоченного обхода.
- Текст документа SHALL храниться **только** в `Chunk.content`; Document body не хранит.

### Ingest (`add_document`)

- Снять Phase 1 ограничение «ровно один chunk без split»; включить default chunker для multi-chunk.
- Порядок: tenant ingest lock → validation → **normalize `content` → `content_hash` → duplicate check** → **default chunking** → **последовательно** per chunk: extract → validate → resolve (exact) → persist entities/facts/`MENTIONS` → release lock → `IngestReport`.
- Chunks одного document SHALL обрабатываться **последовательно**; resolve следующего chunk MAY видеть entities/facts, уже записанные из предыдущих chunks **того же** ingest (§2.1).
- **Atomic ingest (наследие Phase 1):** hard failure → caller получает exception; **partial Document MUST NOT оставаться** в графе. При multi-chunk и нескольких write-транзакциях откат уже закоммиченных chunks — **compensating `delete_document`** по `document_uuid` этого ingest (§9.1.1), не Neo4j rollback across txns.
- Tenant ingest lock (I9) и tenant scope (I8) — без изменений.
- Extraction на chunk — Phase 1 interim (один combined LLM call, I7: только текст **текущего** chunk).

### Обратная совместимость

- Существующие single-chunk сценарии (короткие документы, текущие integration fixtures) SHALL продолжать работать: `chunk_count=1`, без `NEXT_CHUNK`.

**MUST NOT** (запрещено)

- Overlap текста между соседними chunks default chunker.
- Persist Document с `chunk_count`, не совпадающим с фактическим числом созданных Chunk nodes.
- `NEXT_CHUNK` при `chunk_count = 1`.

**INVARIANTS** (инварианты)

- I1–I9 Phase 0–1 сохраняются; multi-chunk не ослабляет I7 (новые entities/facts — из текста **текущего** chunk).
- После успешного ingest все chunks одного `document_uuid` имеют одинаковый `chunk_total`.

---

## Сценарии

### Короткий Markdown — один chunk
**Given** normalized Markdown помещается в один фрагмент ≤ `max_chunk_tokens`  
**When** caller вызывает `add_document`  
**Then** создаётся Document с `chunk_count=1`  
**And** один Chunk с `index=0`, `chunk_total=1`, полным текстом  
**And** есть `HAS_CHUNK`, нет `NEXT_CHUNK`  
**And** extraction и persist проходят как в Phase 1  

---

### Длинный Markdown — multi-chunk default chunker
**Given** normalized Markdown превышает `max_chunk_tokens` и содержит заголовки `#` / `##` / `###`  
**When** caller вызывает `add_document`  
**Then** default chunker создаёт ≥ 2 непересекающихся chunks  
**And** на каждом Chunk корректные `index` и общий `chunk_total`  
**And** `Document.chunk_count` = число chunks  
**And** граф содержит `HAS_CHUNK` от Document к **каждому** Chunk и цепочку `NEXT_CHUNK` между соседними chunks  
**And** каждый chunk проходит extract → persist **последовательно**  

---

### Duplicate `content_hash` — до chunking
**Given** в tenant уже есть Document с тем же `content_hash`  
**When** caller повторно вызывает `add_document` с тем же normalized `content`  
**Then** ingest отклоняется **до** chunking и extraction (Phase 1: constraint / validation error)  
**And** новые Chunk nodes не создаются  

---

### Oversized блок без заголовков — LLM fallback
**Given** normalized текст — один сплошной блок без `#` / `##` / `###` и без `\n---\n`, размер ≫ `max_chunk_tokens`  
**When** caller вызывает `add_document`  
**Then** алгоритмические шаги 1–2 не делят текст  
**And** вызывается LLM text splitter на **`small_llm_model`**  
**And** ingest получает ≥ 1 chunk с содержимым из ответа модели  
**And** extraction запускается **отдельно** per chunk (Phase 1 interim)  

---

### LLM fallback — ошибка модели
**Given** oversized блок и LLM недоступна или вернула ответ без `\n---\n`  
**When** default chunker завершает fallback  
**Then** ingest **не** падает  
**And** chunk(и) формируются из ответа модели или исходного текста (как в референсе)  

---

### Multi-chunk — sequential resolve
**Given** multi-chunk document, entity «Acme Corp» извлечена из chunk 0 и persist'нута  
**When** chunk 1 снова упоминает «Acme Corp»  
**Then** resolve chunk 1 находит существующую entity (exact dedup)  
**And** ingest не создаёт дубликат Entity  

---

### Hard failure mid-ingest — compensating rollback
**Given** multi-chunk ingest, chunks 0..k−1 уже persist'нуты, Document создан  
**When** chunk k падает (LLM, Neo4j, необработанное исключение)  
**Then** текущая write-тxn chunk k откатывается автоматически (Neo4j)  
**And** ingest выполняет **`delete_document(tenant_id, document_uuid)`** для отката chunks 0..k−1 и Document  
**And** caller получает exception; **partial Document в графе не остаётся**  
**And** entities/facts, разделяемые с другими documents (multi-provenance), сохраняются по правилам §9.1.1  

---

### Delete document — multi-chunk cascade
**Given** успешно ingest'нутый multi-chunk document с facts и `MENTIONS`  
**When** вызывается `delete_document`  
**Then** каскад §9.1.1 удаляет все chunks, facts по provenance и Document  
**And** `NEXT_CHUNK` / `HAS_CHUNK` исчезают вместе с nodes  

---

## Вне scope

- Steps 3–7: четырёхшаговый extract/classify pipeline, carry-over между chunks, transactional persist refactor per §6.6.2.
- Caller-supplied pre-chunked fragments (`chunks[]` или иной bypass default chunker).
- Chunking для `content_type=json` beyond Phase 1 flatten (default chunker MAY применяться к flattened YAML-like тексту; отдельный JSON-native chunker — не планируется).
- `expand_adjacent_chunks` в search (Step 16).
- Idempotency по `content_hash` + `idempotency_key` (Step 14).
- Pluggable custom chunker protocol.
- Runtime-configurable token budgets (константы библиотеки достаточны для Step 2).
