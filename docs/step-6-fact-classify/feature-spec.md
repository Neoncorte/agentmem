# Step 6 — Pipeline step 4: classify facts

## Контекст

Step 5 извлекает **изменения** facts per chunk (`{fact, source_uuid, target_uuid}` + optional `uuid` для carry-over update). Step 6 — **dedup & classify** **только этих изменений** против текущего графа tenant: `insert` | `update` | `unchanged`, `predicate`. Затем pipeline **алгоритмически** собирает **target fact set** chunk'а = carry-through (классифицированные facts из carry-over, не затронутые Step 5) **∪** результаты classify.

Step 6 **не** re-classify carry-over: facts без изменений в Step 5 уже классифицированы на предыдущем chunk. Persist в Neo4j — Step 7; на Step 6 допустим **wire + stub persist**.

---

## Ограничения

**MUST** (обязательно)

### Вход

- **Items для classify (LLM + candidate retrieval):** **только** validated fact changes из Step 5 (`fact`, `source_uuid`, `target_uuid`; optional `uuid` для update carry-over). Пустой список → classify **no-op** (без candidate retrieval, без LLM).
- **Carry-over (`prev_chunk_facts`):** target fact set предыдущего chunk — **уже классифицирован**; используется для algorithmic carry-through и как контекст mapper, **не** как input batch classify. Для `index=0` пустой.
- **Target entity set Step 4:** endpoints changes уже resolved; classify **не** меняет `source_uuid` / `target_uuid`.
- **Tenant scope:** все read-path операции (candidate retrieval, distinct predicates) — только `tenant_id` текущего ingest.

### Candidate retrieval (§6.6.1)

- **Только** для items из Step 5 changes (если список не пуст). Per item, **без LLM:**
  1. **Exact short-circuit:** `fact_hash` exact в группе `(source_uuid, target_uuid)` (tenant-scoped). Если найден — **единственный** candidate; vector search **не** выполняется.
  2. **Иначе — vector search (reuse read path):** embed текста `change.fact` → `search_facts` / `RELATES_TO.fact_embedding`, tenant-scoped; top-3; **K = 3**.
- Отдельного candidate-retrieval механизма **нет** — exact **или** reuse fact search (аналог Step 4).
- Candidates в classify prompt как `{id, fact, predicate, …}`; **`id`** — первая секция uuid до `-`; полный uuid LLM **не** видит.
- Mapper **`id` ↔ full uuid** строится до LLM call (candidates + carry-over/document facts из changes) и применяется к output до post-validation.

### LLM classify

- **Один batch call** на chunk — **только если** Step 5 changes не пуст.
- Модель — основная extraction-модель (`model` в конфиге LLM-клиента), не `small_llm_model`; не embedder.
- **Predicate vocabulary:** все distinct predicates tenant'а (read path, без LLM); в prompt — soft vocabulary с инструкцией **prefer reuse** при семантической эквивалентности; новый predicate допустим, если существующий не подходит.
- **Structured output per item:**
  - `action`: `insert` | `update` | `unchanged`
  - `id`: optional — первая секция uuid существующего fact для `update` / `unchanged`; MUST be null для `insert`
  - `fact` — классифицированный natural-language текст
  - `predicate`: string в `SCREAMING_SNAKE_CASE`

### Post-validation (§6.5.1 step 4 gates)

Детерминированно, без LLM. Rejected item → warning, не входит в target set.

| Gate | Правило |
|------|---------|
| `insert` | `id` MUST be null |
| `update` / `unchanged` | `id` MUST resolve в mapper (candidate или carry-over/document uuid) |
| Fact text | non-empty после strip; `len(fact.strip()) ≥ MIN_FACT_LENGTH` (**10**) |
| Predicate | `upper()` → `^[A-Z][A-Z0-9_]*$` |
| Endpoints | `source_uuid`, `target_uuid` из Step 5 — валидные uuids target entity set |
| Duplicate insert | reject `insert`, если exact `fact_hash` уже есть в `(source, target)` group среди candidates/graph |
| Orphan `id` | reject |

Элемент с invalid/unparseable classify output → **reject + warning** (default).

### Algorithmic resolution & target fact set

**Два независимых понятия:**

| | Carry-through | Classify `action: unchanged` |
|--|---------------|------------------------------|
| **Что** | Fact из carry-over, **не** в Step 5 output | Item из Step 5 output, duplicate graph fact |
| **LLM** | Нет | Да (classify batch) |
| **В target set** | As-is из carry-over | Matched graph fact, без patch |

- `insert` → новая запись target set (provisional `uuid` in-memory до persist)
- `update` → patch `{fact, predicate}` matched fact в target set
- `unchanged` (classify action) → matched graph fact в target set без patch полей
- **Target fact set** = **carry-through** (carry-over минус facts, затронутые Step 5 changes) **∪** classify results для changes
- Пустой Step 5 changes → target set = `prev_chunk_facts` без LLM
- Записи target set: `{uuid, fact, predicate, source_uuid, target_uuid}` для downstream (Step 7, carry-over следующего chunk)

### Record / replay

- Classify prompt — record/replay fixtures по [knowledge-base-testing-principles.md](../knowledge-base-testing-principles.md).
- Unit-тесты — `@pytest.mark.replay`; CI replay only.

### Интеграция с ingest

- `add_document` SHALL вызывать classify **после** fact extract (Step 5), **до** persist chunk.
- Carry-over facts между chunks SHALL строиться из **target fact set** Step 6, не из raw extract output Step 5.

**MUST NOT** (запрещено)

- Persist facts, `RELATES_TO`, embeddings batch refactor (Step 7).
- Re-classify или batch'ить в LLM facts из carry-over, не попавшие в Step 5 changes.
- Передавать в prompt/schema поле `short_id`, `match_uuid` или полный uuid (только **`id`**).
- LLM на candidate retrieval, read path search или загрузку predicate vocabulary.
- Document-level dedup batch в памяти.
- Использовать `small_llm_model` для fact classify.
- Присваивать или валидировать `valid_at` / `invalid_at` (Step 15, deferred).

**INVARIANTS** (инварианты)

- I4: dedup/classify — LLM + candidate retrieval; persist только после validation.
- I5: semantically same fact → merge semantics enforced на persist (Step 7); classify определяет `action` и matched target.
- I8/I9: tenant scope и ingest lock без изменений.
- `MIN_FACT_LENGTH = 10` — hard gate post-validation fact text.

---

## Сценарии

### Insert — новый fact, нет кандидатов
**Given** change `{fact, source_uuid, target_uuid}` без fact `uuid`, candidate retrieval пуст  
**When** LLM возвращает `action: insert`, `id: null`, valid `predicate`  
**Then** post-validation принимает  
**And** target set содержит новую запись с provisional uuid  

---

### Update — merge с graph candidate
**Given** change без document-local fact `uuid`, candidate с тем же `(source, target)` и похожим fact  
**When** LLM возвращает `action: update`, valid `id`, обновлённый `fact` и `predicate`  
**Then** mapper remap → full uuid  
**And** target set обновляет matched fact  

---

### Unchanged — duplicate extract change vs graph
**Given** item в Step 5 changes и strong graph candidate  
**When** LLM возвращает `action: unchanged`, valid `id`  
**Then** элемент принят  
**And** target set включает matched graph fact без patch полей  

---

### Predicate reuse
**Given** tenant уже использует predicate `WORKS_AT`  
**When** LLM classify для semantically equivalent fact возвращает `predicate: "WORKS_AT"`  
**Then** post-validation принимает  
**And** новый synonym-predicate **не** создаётся без необходимости  

---

### Нет Step 5 changes — classify no-op
**Given** non-empty `prev_chunk_facts`, Step 5 changes пуст  
**When** pipeline собирает target fact set chunk'а  
**Then** candidate retrieval и LLM classify **не** выполняются  
**And** target set = `prev_chunk_facts` без изменений  

---

### Carry-through + classify нового fact
**Given** carry-over с классифицированным fact F (не в Step 5 output); Step 5 change — новый fact G  
**When** classify успешен для G  
**Then** target set = {F carry-through} ∪ {G classified}  
**And** F не проходил LLM classify на этом chunk  

---

### Reject — orphan id
**Given** LLM `action: update`, `id` не в mapper  
**When** post-validation  
**Then** элемент отклонён + warning  

---

### Reject — invalid predicate
**Given** LLM возвращает `predicate: "works-at"`  
**When** post-validation  
**Then** элемент отклонён  

---

### Reject — duplicate insert в group
**Given** exact `fact_hash` change уже существует в `(source, target)` group  
**When** LLM `action: insert`  
**Then** элемент отклонён  

---

### Record/replay
**Given** фиксированные changes, candidates, predicate vocabulary, model config  
**When** unit-тест с `ReplayLLMClient`  
**Then** fingerprint совпадает с fixture  
**And** target set детерминирован  

---

## Вне scope

- Step 7: single Neo4j transaction, `RELATES_TO`, union `source_chunk_uuids`, embeddings batch, полный persist refactor.
- Step 9: fact candidate retrieval hardening (tunable K, дополнительные short-circuit).
- Step 15: `valid_at` / `invalid_at`, temporal invalidation on predicate succession (deferred, eval-driven).
- Step 15: predicate vocabulary cap (top-K by frequency).
- Step 18: eval-driven anti-hallucination gates.
- Tunable conservative fallback «invalid classify → insert».

## Открытые вопросы

Нет.
