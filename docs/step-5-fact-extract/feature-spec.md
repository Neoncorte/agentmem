# Step 5 — Pipeline step 3: extract facts

## Контекст

Step 4 формирует **target entity set** chunk'а (carry-through + classify results). Step 5 — **extract facts**: из текста текущего chunk извлечь `{fact, source, target}` для **новых** facts и **изменений** относительно carry-over facts предыдущего chunk **того же document**.

Шаг выполняется **per chunk** внутри `add_document` **после** entity classify (Step 4), **до** fact classify (Step 6). На первом chunk (`index=0`) carry-over facts пустой. Результат — **extracted fact changes** для Step 6. Facts из carry-over **без изменений** не входят в output и **не** отправляются в Step 6 classify — они уже классифицированы на предыдущем chunk и переносятся в target fact set текущего chunk через carry-through (Step 6). Persist facts в Neo4j — Step 7; на Step 5 допустим **wire + stub** без полного persist refactor.

---

## Ограничения

**MUST** (обязательно)

### Вход шага (§6.4.3)

- **Обязательные параметры:** `chunk_text` (текст текущего Chunk); **full target entity set** Step 4 — все entities **уже классифицированы** (carry-through с предыдущего chunk или classify на этом chunk); каждая запись `{uuid, name, summary, entity_type}` (`entity_type: str | null` из classify); `prev_chunk_facts` — target fact set предыдущего chunk (in-memory carry-over с полным `uuid` внутри pipeline).
- Для chunk с `index=0` список `prev_chunk_facts` SHALL быть **пустым**.
- Для chunk с `index>0` carry-over SHALL содержать **target fact set** предыдущего chunk (результат Step 6 classify facts предыдущего chunk). До реализации Step 6 допустим **stub/фикстурный** carry-over в unit-тестах.
- В prompt **не** передаётся текст других chunks или documents; **не** передаётся target fact set из графа tenant (только in-memory carry-over document).
- **Predicates:** в prompt **не** передаются; read distinct predicates tenant'а и назначение `predicate` — Step 6 (classify facts).

### Short ID mapper (§6.4)

- **Entity endpoints:** перед LLM call pipeline SHALL построить mapper **`id` ↔ full uuid** для всех entities в **target entity set** Step 4. Значение **`id`** — первая секция uuid до первого `-`; в prompt target entities — `{id, name, summary}`; полный uuid LLM **не** видит.
- **Carry-over facts:** mapper **`id` ↔ full uuid`** для всех fact uuid во входном `prev_chunk_facts`. В prompt carry-over facts — `{id, fact, source, target}`; `source`/`target` — **`id` или name** entity из target entity set (не full uuid).
- После LLM call, **до** post-validation, optional `id` fact в output SHALL быть **remap** на полный `uuid` carry-over fact; `source`/`target` SHALL быть **resolve** в full uuid entities target set (по `id` mapper или normalized name).
- Неразрешимый fact `id`, `source` или `target` → reject элемента.

### LLM call

- Один structured LLM call на chunk; модель — основная extraction-модель (`model` в конфиге LLM-клиента), не `small_llm_model`.
- **Structured output (LLM schema):** JSON-список `{fact, source, target}`; optional **`id`** — только для update существующей carry-over fact.
- **Carry-over facts в prompt:** `{id, fact, source, target}` — то же поле `id`, что и в output.
- **Target entity set в prompt:** `{id, name, summary}` — полный набор Step 4 для привязки endpoints.
- Список SHALL содержать **только изменения** относительно carry-over:
  - **новые** facts, явно выводимые из текста текущего chunk и связывающие entities из target entity set;
  - **обновления** facts из carry-over, у которых изменился `fact` и/или endpoints (`source`/`target`) по сравнению с carry-over.
- Facts из carry-over **без изменений** SHALL **не** включаться в output.
- Для обновления carry-over fact output MAY содержать optional **`id`**, ссылающийся на запись carry-over; если поле присутствует — MUST совпадать с `id` соответствующей записи во входном carry-over.
- **Unary facts:** `source` и `target` MUST resolve в **одну и ту же** entity target set (scalar attributes, self-loop на persist — I3); **binary facts:** distinct endpoints.
- Пустой список facts — **валидный** structured output: LLM решила, что в chunk нет извлекаемых facts или изменений; это **не** ошибка и **не** warning.

### Prompt policy (§6.4.3, I7)

- Новые facts — **только** из текста **текущего** chunk; world knowledge и текст других chunks/documents **запрещены**.
- Carry-over — **только** для updates существующих записей carry-over; не для извлечения facts, не обоснованных текстом текущего chunk.
- `fact` — natural language, self-contained, 1 предложение где возможно; без filler.
- Prefer full entity names из target set, когда chunk их даёт.
- Unary self-loop semantics: scalar attributes одной entity (`source == target`).

### Post-validation (§6.5.1 step 3 gates)

Детерминированная проверка **без LLM** после LLM call. Элемент, не прошедший gate, **отклоняется** (не передаётся на Step 6); причина — warning.

| Gate | Правило |
|------|---------|
| Fact text | non-empty после strip |
| Min length | `len(fact.strip()) ≥ MIN_FACT_LENGTH` (**10**) |
| Endpoints exist | `source` и `target` resolve в entities **target entity set** Step 4 |
| Carry-over fact id | если указан `id` в LLM output — MUST resolve в mapper carry-over facts |
| Дубликаты в batch | две записи с одинаковым resolved `(source_uuid, target_uuid, normalized fact text)` в одном output → **первая принимается**, вторая reject + warning |

Structural gates **не** включают: endpoint-in-fact / fuzzy token match (I2); predicate format (Step 6); evidence / verbatim substring fact ⊆ chunk (Step 18); algorithmic I7 substring gate.

### Результат шага

- Успешно прошедшие validation элементы — **extracted fact changes** для Step 6: только **новые** и **изменённые** facts (`{fact, source_uuid, target_uuid}` + optional `uuid` fact для updates carry-over).
- Facts из carry-over **без изменений** не входят в результат Step 5 и **не** отправляются в Step 6 classify.
- Пустой результат после validation (LLM вернула `[]`) — нормальный исход шага; warnings не добавляются (если не было rejected items).
- Шаг **не** присваивает `predicate`, **не** выполняет dedup/classify facts, **не** пишет в Neo4j, **не** вычисляет `fact_hash` для persist.

### Record / replay

- Новый fact-extract prompt SHALL быть покрыт record/replay fixtures по [knowledge-base-testing-principles.md](../knowledge-base-testing-principles.md): fingerprint по содержимому запроса (model, messages, structured schema, max_tokens).
- Unit-тесты шага — `@pytest.mark.replay`; CI — replay only, без live API.
- При изменении текста prompt или structured schema — локально `record-missing`, коммит новых fixtures.

### Интеграция с ingest

- `add_document` SHALL вызывать **fact extract** (этот шаг) **после** entity classify (Step 4), **до** fact classify (Step 6).
- До Step 6 ingest **не** классифицирует facts; до Step 7 — **не** persist facts в целевом transactional path (stub допустим для unit/integration interim).
- Carry-over facts между chunks SHALL готовиться из **target fact set** Step 6 (не из raw extract output Step 5); на Step 5 достаточно wire extract + validation в pipeline loop.

**MUST NOT** (запрещено)

- Передавать predicates tenant'а в prompt (Step 6).
- Присваивать `predicate`, `valid_at`, `invalid_at` (Step 6 / Step 11).
- Persist facts, `RELATES_TO`, embeddings batch refactor (Step 7).
- Candidate retrieval или vector search для facts (Step 6, §6.6.1).
- Передавать в prompt/schema поле `short_id`, `match_uuid` или полный uuid (только **`id`** для carry-over facts и entity endpoints).
- LLM на read path search.
- Document-level dedup batch в памяти.
- Использовать `small_llm_model` для fact extraction.
- Re-extract или batch'ить в LLM facts из carry-over, не попавшие в changes (unchanged carry-through — алгоритмически на Step 6).
- Требовать `evidence` / verbatim quotes в structured output (Step 18).

**INVARIANTS** (инварианты)

- I3: unary (`source_uuid == target_uuid`) и binary (distinct endpoints) — допустимы после resolve; семантика self-loop enforced на persist.
- I7: новые facts — только из текста текущего chunk (prompt policy); carry-over — только для updates.
- I8/I9: шаг не меняет правила tenant scope и ingest lock.
- `MIN_FACT_LENGTH = 10` — hard gate post-validation.

---

## Сценарии

### Первый chunk — только новые binary facts
**Given** document с одним chunk (`index=0`), непустой `chunk_text`, непустой target entity set Step 4, пустой `prev_chunk_facts`  
**When** выполняется fact extract  
**Then** LLM возвращает список `{fact, source, target}` с endpoints из target entity set  
**And** каждый элемент проходит post-validation (min length, endpoints resolve)  
**And** в LLM output нет fact `id`  

---

### Первый chunk — unary fact (self-loop)
**Given** target entity set содержит «CompanyX»  
**When** LLM возвращает `{fact: "CompanyX was founded in 2020.", source: "CompanyX", target: "CompanyX"}`  
**Then** `source` и `target` resolve в одну entity  
**And** элемент принят как unary fact change  

---

### Multi-chunk — carry-over без изменений
**Given** chunk с `index=1`, `prev_chunk_facts` содержит классифицированный fact F  
**When** LLM возвращает **пустой** список (fact/endpoints не изменились)  
**Then** post-validation принимает пустой список  
**And** F **не** попадает в Step 6 classify — повторная классификация не нужна  
**And** F остаётся в target fact set текущего chunk через carry-through (Step 6)  

---

### Multi-chunk — update fact текста carry-over (с id)
**Given** carry-over fact с uuid, в prompt `{id: "f1a2b3c4", fact: "Old fact.", source: "a1b2c3d4", target: "e5f6g7h8"}`  
**And** `chunk_text` содержит обновлённую формулировку  
**When** LLM возвращает `{id: "f1a2b3c4", fact: "Updated fact from chunk 2.", source: "a1b2c3d4", target: "e5f6g7h8"}`  
**Then** mapper remap fact `id` → full uuid carry-over  
**And** endpoints resolve через entity id mapper  
**And** элемент проходит validation  

---

### Endpoints по entity name без id
**Given** target entity set содержит entity «Acme Corp» с `id: "a1b2c3d4"`  
**When** LLM возвращает `{fact: "Alice works at Acme Corp.", source: "Alice", target: "Acme Corp"}` без entity `id`  
**Then** post-validation resolve `source`/`target` по normalized name  
**And** элемент принят с full `source_uuid` / `target_uuid`  

---

### Endpoints по entity id
**Given** target entity set с `{id: "a1b2c3d4", name: "Alice"}` и `{id: "e5f6g7h8", name: "Acme Corp"}`  
**When** LLM возвращает `{fact: "Alice works at Acme Corp.", source: "a1b2c3d4", target: "e5f6g7h8"}`  
**Then** mapper remap entity ids → full uuids  
**And** элемент принят  

---

### Пустой список facts
**Given** валидный `chunk_text`, target entity set и carry-over  
**When** LLM возвращает по схеме пустой список `[]`  
**Then** post-validation принимает результат  
**And** warnings **не** добавляются  
**And** Step 6 classify получает **только** extract changes (пустой набор)  

---

### Reject — fact слишком короткий
**Given** LLM возвращает `{fact: "short", source: "A", target: "B"}` с `len(fact.strip()) < 10`  
**When** post-validation  
**Then** элемент отклонён  
**And** warning указывает `MIN_FACT_LENGTH`  

---

### Reject — endpoint не в target entity set
**Given** target entity set без entity «Unknown Corp»  
**When** LLM возвращает fact с `target: "Unknown Corp"`  
**Then** элемент отклонён  
**And** warning указывает неразрешимый endpoint  

---

### Reject — orphan fact id
**Given** carry-over без fact с `id` `"deadbeef"`  
**When** LLM возвращает `{id: "deadbeef", fact: "…", source: "…", target: "…"}`  
**Then** элемент отклонён  
**And** warning указывает неразрешимый carry-over fact id  

---

### Reject — дубликат в batch
**Given** LLM возвращает два элемента с одинаковым resolved `(source_uuid, target_uuid, normalized fact text)`  
**When** post-validation  
**Then** первый элемент принимается  
**And** второй отклонён с warning  

---

### Reject — пустой fact text
**Given** LLM возвращает `{fact: "   ", source: "A", target: "B"}`  
**When** post-validation  
**Then** элемент отклонён  

---

### Record/replay — стабильный fingerprint
**Given** фиксированные `chunk_text`, target entity set, carry-over facts и конфиг модели  
**When** unit-тест вызывает fact extract с `ReplayLLMClient`  
**Then** fingerprint запроса совпадает с записанной fixture  
**And** structured output парсится и проходит validation как при record  

---

## Вне scope

- Step 6: classify facts — candidate retrieval, `insert` | `update` | `unchanged`, `predicate`, algorithmic target fact set.
- Step 7: single Neo4j transaction, persist `RELATES_TO`, embeddings batch, `MENTIONS`, полный carry-over contract.
- Step 11: `reference_time`, `valid_at` / `invalid_at` в prompt и classify output.
- Step 15: predicate prompt cap (top-K by frequency).
- Step 18: eval-driven anti-hallucination (evidence quotes, verbatim ⊆ chunk).
- Phase 1 `ExtractedFact` с полем `predicate` в structured output extract — заменяется `{fact, source, target}` без predicate.
- Persist facts и integration assertions на `RELATES_TO` / `facts_created` counters (Step 7).
- `fact_hash` computation и exact dedup (Step 6 classify / persist).

## Открытые вопросы

Нет.
