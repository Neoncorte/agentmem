# Step 4 — Pipeline step 2: classify entities

## Контекст

Step 3 извлекает **изменения** entities per chunk (`{name, summary}` + optional `uuid` для carry-over update). Step 4 — **dedup & classify** **только этих изменений** против текущего графа tenant: `insert` | `update` | `unchanged`, `entity_type`. Затем pipeline **алгоритмически** собирает **target entity set** chunk'а = carry-through (уже классифицированные entities из carry-over, не затронутые Step 3) **∪** результаты classify.

Step 4 **не** re-classify carry-over: entities без изменений в Step 3 уже классифицированы на предыдущем chunk. Persist в Neo4j — Step 7; на Step 4 допустим **wire + stub persist**.

---

## Ограничения

**MUST** (обязательно)

### Вход

- **Items для classify (LLM + candidate retrieval):** **только** validated entity changes из Step 3 (`name`, `summary`; optional `uuid` для update carry-over / document-local entity). Пустой список → classify **no-op** (без candidate retrieval, без LLM).
- **Carry-over (`prev_chunk_entities`):** target entity set предыдущего chunk — **уже классифицирован**; используется для algorithmic carry-through и как контекст mapper, **не** как input batch classify. Для `index=0` пустой.
- **Tenant scope:** все read-path операции (candidate retrieval) — только `tenant_id` текущего ingest.

### Candidate retrieval (§6.6.1)

- **Только** для items из Step 3 changes (если список не пуст). Per item, **без LLM:**
  1. **Exact short-circuit:** normalized name → alias index (tenant-scoped). Если найден — **единственный** candidate; vector search **не** выполняется.
  2. **Иначе — vector search (reuse read path):** embed `change.name` → `search_entities` / `Entity.name_embedding`, tenant-scoped; top-3; **K = 3**.
- Отдельного candidate-retrieval механизма **нет** — exact **или** reuse entity search.
- Candidates передаются в classify prompt как `{id, name, summary, …}`; **`id`** — первая секция uuid до `-`; полный uuid LLM **не** видит.
- Mapper **`id` ↔ full uuid** строится до LLM call (candidates + carry-over/document entities из changes) и применяется к output до post-validation.

### LLM classify

- **Один batch call** на chunk — **только если** Step 3 changes не пуст.
- Модель — основная extraction-модель (`model` в конфиге LLM-клиента), не `small_llm_model`; не embedder.
- **`entity_type`:** free-form string | null; LLM назначает тип без фиксированного seed list. Если в графе tenant уже есть distinct `entity_type` — они MAY быть переданы в prompt как soft vocabulary (подсказка, не ограничение).
- **Structured output per item:**
  - `action`: `insert` | `update` | `unchanged`
  - `id`: optional — первая секция uuid существующей entity для `update` / `unchanged`; MUST be null для `insert`
  - `name`, `summary` — классифицированные значения (summary merge — часть этого output, отдельный LLM call **не** нужен)
  - `entity_type`: string | null
- Consolidated `summary` entity после merge с candidates/carry-over; в **prompt** soft target **`ENTITY_SUMMARY_SOFT_LIMIT`** (~400 символов). Post-validation: `len ≤ MAX_ENTITY_SUMMARY_LENGTH` (**500**) — запас на типичный drift модели.

### Post-validation (§6.4.2, §6.5.1)

Детерминированно, без LLM. Rejected item → warning, не входит в target set.

| Gate | Правило |
|------|---------|
| `insert` | `id` MUST be null |
| `update` / `unchanged` | `id` MUST resolve в mapper (candidate или carry-over/document uuid) |
| Name | non-empty после strip |
| Summary | non-empty после strip; `len ≤ MAX_ENTITY_SUMMARY_LENGTH` (500); prompt — soft target `ENTITY_SUMMARY_SOFT_LIMIT` (~400) |
| Orphan `id` | reject |

Элемент с invalid/unparseable classify output → **reject + warning** (default). Tunable fallback «treat as insert» — вне scope Step 4, если не согласовано отдельно.

### Algorithmic resolution & target entity set

**Два независимых понятия:**

| | Carry-through | Classify `action: unchanged` |
|--|---------------|------------------------------|
| **Что** | Entity из carry-over, **не** в Step 3 output | Item из Step 3 output, duplicate graph entity |
| **LLM** | Нет | Да (classify batch) |
| **В target set** | As-is из carry-over | Matched graph entity, без patch |

- `insert` → новая запись target set (provisional `uuid` in-memory до persist)
- `update` → patch `{name, summary, entity_type?}` matched entity в target set
- `unchanged` (classify action) → matched graph entity в target set без patch полей
- **Target entity set** = **carry-through** (carry-over минус entities, затронутые Step 3 changes) **∪** classify results для changes
- Пустой Step 3 changes → target set = `prev_chunk_entities` без LLM
- Записи target set: `{uuid, name, summary}` (+ `entity_type` где применимо для downstream)

### Record / replay

- Classify prompt — record/replay fixtures по [knowledge-base-testing-principles.md](../knowledge-base-testing-principles.md).
- Unit-тесты — `@pytest.mark.replay`; CI replay only.

### Интеграция с ingest

- `add_document` SHALL вызывать classify **после** entity extract, **до** persist chunk.
- Interim Phase 1 exact-dedup persist для entities SHALL быть **заменён** решениями classify (stub persist допустим до Step 7).
- Carry-over между chunks SHALL строиться из **target entity set** Step 4, не из stub merge Step 3.

**MUST NOT** (запрещено)

- Persist facts, `MENTIONS`, embeddings batch refactor (Step 7).
- Re-classify или batch'ить в LLM entities из carry-over, не попавшие в Step 3 changes.
- Передавать в prompt/schema поле `short_id`, `match_uuid` или полный uuid (только **`id`**).
- LLM на candidate retrieval или read path search.
- Document-level dedup batch в памяти.
- Concat summary без LLM consolidation при update/insert.
- Использовать `small_llm_model` для entity classify.

**INVARIANTS** (инварианты)

- I4: dedup/classify — LLM + candidate retrieval; persist только после validation.
- I8/I9: tenant scope и ingest lock без изменений.
- `MAX_ENTITY_SUMMARY_LENGTH = 500` — hard gate post-validation entity summary; prompt soft target: `ENTITY_SUMMARY_SOFT_LIMIT` (~400 chars, headroom для model drift).

---

## Сценарии

### Insert — новая entity, нет кандидатов
**Given** change `{name, summary}` без `uuid`, candidate retrieval пуст  
**When** LLM возвращает `action: insert`, `id: null`  
**Then** post-validation принимает  
**And** target set содержит новую запись с provisional uuid  

---

### Update — merge с graph candidate
**Given** change без document-local `uuid`, candidate «Acme Corp» с `id`  
**When** LLM возвращает `action: update`, `id` = id candidate, обновлённый summary  
**Then** mapper remap → full uuid  
**And** target set обновляет matched entity  

---

### Unchanged — duplicate extract change vs graph
**Given** item в Step 3 changes и strong graph candidate  
**When** LLM возвращает `action: unchanged`, valid `id`  
**Then** элемент принят  
**And** target set включает matched graph entity без patch полей  
**And** carry-through entities из carry-over не затронуты  

---

### Нет Step 3 changes — classify no-op
**Given** non-empty `prev_chunk_entities` (уже классифицированный target set), Step 3 changes пуст  
**When** pipeline собирает target entity set chunk'а  
**Then** candidate retrieval и LLM classify **не** выполняются  
**And** target set = `prev_chunk_entities` без изменений  

---

### Carry-through + classify новой entity
**Given** carry-over с уже классифицированной entity A (не в Step 3 output); Step 3 change — новая B  
**When** classify успешен для B  
**Then** target set = {A carry-through} ∪ {B classified}  
**And** A не проходила LLM classify на этом chunk  

---

### Update carry-over entity (uuid из Step 3)
**Given** change с `uuid` carry-over entity  
**When** LLM `action: update`, `id` = id той же entity (или graph duplicate)  
**Then** validation принимает  
**And** carry-over uuid сохраняется или merge'ится по action  

---

### Reject — orphan id
**Given** LLM `action: update`, `id` не в mapper  
**When** post-validation  
**Then** элемент отклонён + warning  
**And** не входит в target set  

---

### Reject — insert с id
**Given** LLM `action: insert`, non-null `id`  
**When** post-validation  
**Then** элемент отклонён  

---

### Reject — summary слишком длинный
**Given** LLM возвращает summary длиной 501 символ  
**When** post-validation  
**Then** элемент отклонён  
**And** warning указывает превышение `MAX_ENTITY_SUMMARY_LENGTH` (500)  

---

### Пустой batch после validation
**Given** non-empty Step 3 changes, все rejected classify  
**When** pipeline собирает target entity set  
**Then** target set = только carry-through из carry-over  
**And** warnings накоплены  

---

### Record/replay
**Given** фиксированные changes, candidates, model config  
**When** unit-тест с `ReplayLLMClient`  
**Then** fingerprint совпадает с fixture  
**And** target set детерминирован  

---

## Вне scope

- Step 5–6: extract/classify facts.
- Step 7: single Neo4j transaction, embeddings batch, `MENTIONS`, полный persist refactor.
- Step 8: candidate retrieval hardening (alias cache refresh, tunable K).
- Step 10–11: regression corpus metrics; temporal fields.
- Step 18: eval-driven anti-hallucination gates.
- Tunable conservative fallback «invalid classify → insert».

## Открытые вопросы

Нет.
