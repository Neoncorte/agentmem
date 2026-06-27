# Step 3 — Pipeline step 1: extract entities

## Контекст

Phase 1 использовал **один combined LLM call** (entities + facts) на chunk. Целевой per-chunk pipeline (§6.4) разбивает extraction на **четыре последовательных шага**; первый — **extract entities**: из текста текущего chunk извлечь `{name, summary}` для новых сущностей и изменений относительно carry-over предыдущего chunk **того же document**.

Step 3 вводит этот шаг и **сразу выводит из эксплуатации** Phase 1 combined extract: dedicated prompt entity extract, post-validation, id mapper, record/replay fixtures; **удаление** combined prompt/models/tests/fixtures. Шаг выполняется **per chunk** внутри `add_document`; на первом chunk (`index=0`) carry-over пустой. Результат передаётся в Step 4 (classify entities). Извлечение facts — Step 5; до него ingest не вызывает combined extract для facts.

---

## Ограничения

**MUST** (обязательно)

### Вход шага (§6.4.1)

- **Обязательные параметры:** `chunk_text` (текст текущего Chunk); `prev_chunk_entities` — список записей carry-over с полным `uuid` внутри pipeline.
- В **prompt и structured output для LLM** carry-over и updates передаются полем **`id`** (не `short_id`, не full uuid); pipeline до вызова и после ответа маппит `id` ↔ full uuid (§ Short ID mapper).
- Для chunk с `index=0` список `prev_chunk_entities` SHALL быть **пустым**.
- Для chunk с `index>0` carry-over SHALL содержать **target entity set** предыдущего chunk (результат Step 4 classify entities предыдущего chunk). На этапе Step 3 допустим **stub/фикстурный** carry-over в unit-тестах до реализации Step 4.
- В prompt **не** передаётся текст других chunks или documents; **не** передаются facts, predicates, target entity set из графа tenant (это шаги 2b/2c/2d).

### LLM call

- Один structured LLM call на chunk; модель — основная extraction-модель (`model` в конфиге LLM-клиента), не `small_llm_model`.
- **Structured output (LLM schema):** JSON-список элементов `{name, summary}`; optional **`id`** — только для update существующей carry-over entity.
- **Carry-over в prompt:** `{id, name, summary}` — то же поле `id`, что и в output.
- Список SHALL содержать **только изменения** относительно carry-over:
  - **новые** entities, явно упомянутые в тексте текущего chunk;
  - **обновления** entities из carry-over, у которых изменились `name` и/или `summary` по сравнению с carry-over.
- Entities из carry-over **без изменений** SHALL **не** включаться в output.
- Для обновления carry-over entity output MAY содержать optional **`id`**, ссылающийся на запись carry-over; если поле присутствует — MUST совпадать с `id` соответствующей записи во входном carry-over.
- Update carry-over entity MAY быть без `id`: если `name` **идентичен** (после normalize) name записи carry-over — post-validation SHALL трактовать элемент как update и привязать `uuid` этой carry-over entity.
- Новые entities (имя не совпадает ни с одной carry-over записью) SHALL **не** содержать `id`.
- Пустой список entities — **валидный** structured output: LLM решила, что в chunk нет извлекаемых entities или изменений; это **не** ошибка и **не** warning.

### Prompt policy (§6.4.1, I7)

- Новые entities — **только** из текста **текущего** chunk; world knowledge и текст других chunks/documents **запрещены**.
- Carry-over — **только** для updates существующих записей; не для извлечения entities, отсутствующих в тексте текущего chunk.
- Prefer full names, когда chunk их даёт.
- `summary` — контекст упоминания entity **в текущем chunk**; 1–3 фактических предложения; без filler («mentioned», «discussed», …).
- В **prompt** для LLM указать лимит summary **~200 символов** (soft target). Post-validation допускает до **300** (`MAX_ENTITY_SUMMARY_LENGTH`): запас на типичный drift модели, когда фактическая длина чуть превышает инструкцию в prompt.

### Short ID mapper (§6.4)

- Перед LLM call pipeline SHALL построить mapper **`id` ↔ full uuid** для всех uuid во входном carry-over.
- Значение **`id`** — первая секция uuid до первого `-` (например `a1b2c3d4` из `a1b2c3d4-e5f6-7890-…`); в prompt и LLM schema поле называется **`id`**, не `short_id`.
- В prompt carry-over entities передаются как `{id, name, summary}`; полный uuid LLM **не** видит.
- После LLM call, **до** post-validation, optional `id` в output SHALL быть **remap** на полный `uuid` carry-over (внутреннее представление результата шага); неразрешимый `id` → reject элемента.

### Post-validation (§6.4.1, §6.5.1)

Детерминированная проверка **без LLM** после каждого LLM call. Элемент, не прошедший gate, **отклоняется** (не передаётся на Step 4); причина — warning.

| Gate | Правило |
|------|---------|
| Name | non-empty после strip |
| Summary | non-empty после strip; `len ≤ 300` (hard gate); prompt instructs LLM **~200** chars |
| Carry-over id | если указан `id` в LLM output — MUST resolve в mapper carry-over |
| Дубликаты в batch | две записи с одинаковым normalized name в одном output → **первая принимается**, вторая reject + warning |
| Carry-over по name | если `id` отсутствует, но normalized name совпадает с ровно одной carry-over entity → update, привязать её `uuid` |

Structural gates **не** включают algorithmic проверку I7 (substring entity name/summary в chunk text) — I7 обеспечивается prompt policy на этом шаге; eval-driven anti-hallucination — Step 18 (§6.5.2).

### Результат шага

- Успешно прошедшие validation элементы — **extracted entity changes** для Step 4: только **новые** и **изменённые** entities (`{name, summary}` + optional `uuid` для updates).
- Entities из carry-over **без изменений** не входят в результат Step 3 и **не** отправляются в Step 4 classify — они уже классифицированы на предыдущем chunk и переносятся в target entity set текущего chunk без повторного LLM-classify.
- Пустой результат после validation (LLM вернула `[]`) — нормальный исход шага; warnings не добавляются.
- Шаг **не** присваивает `entity_type`, **не** выполняет dedup/classify, **не** пишет в Neo4j.

### Record / replay

- Новый prompt SHALL быть покрыт record/replay fixtures по [knowledge-base-testing-principles.md](../knowledge-base-testing-principles.md): fingerprint по содержимому запроса (model, messages, structured schema, max_tokens).
- Unit-тесты шага — `@pytest.mark.replay`; CI — replay only, без live API.
- При изменении текста prompt или structured schema — локально `record-missing`, коммит новых fixtures.

### Интеграция с ingest и удаление combined extract

- `add_document` SHALL вызывать **entity extract** (этот шаг) вместо Phase 1 combined LLM call для entities.
- Phase 1 **combined extract** SHALL быть **удалён** в рамках Step 3 — без parallel path и без «wire-only» заглушки:
  - combined prompt и `extract_from_chunk` (или эквивалент);
  - модели structured output, используемые **только** combined path (`ExtractionResult`, Phase 1 `ExtractedEntity` / `ExtractedFact` с полями combined extract);
  - unit- и replay-тесты, покрывающие **только** combined extract;
  - replay fixtures LLM, привязанные **только** к combined prompt (не переиспользуемые entity-extract prompt).
- Integration-тесты ingest SHALL быть обновлены под новый pipeline (entity extract); сценарии, проверяющие **только** combined extract, удаляются, не дублируются.
- До Step 5 (extract facts) ingest **не** извлекает facts через LLM; persist facts и связанные integration assertions — в scope Step 5, не Step 3.
- До Step 4 (classify entities) допустим interim persist по Phase 1 exact-dedup rules **только** для прошедших validation entity changes (stub classify); полный classify pipeline — Step 4.

**MUST NOT** (запрещено)

- Извлекать facts, predicates, temporal fields на этом шаге.
- Присваивать `entity_type` (это Step 4 classify entities).
- Persist entities или вызывать candidate retrieval / vector search (Step 4, §6.6.1).
- Передавать в prompt/schema поле `short_id` или полный uuid для carry-over (только **`id`**).
- Включать в prompt текст chunks/documents, кроме `chunk_text` текущего chunk.
- Использовать `small_llm_model` для entity extraction.
- Сохранять Phase 1 combined extract path, его prompt, модели или тесты «на потом» (Step 7).

**INVARIANTS** (инварианты)

- I7: новые entities на этом шаге — только из текста текущего chunk (prompt policy); carry-over — только для updates.
- I8/I9: шаг не меняет правила tenant scope и ingest lock; при wire в ingest lock уже удержан.
- `MAX_ENTITY_SUMMARY_LENGTH = 300` — hard gate post-validation.
- Prompt policy: LLM instructed **max ~200 chars** for summary (headroom для model drift).

---

## Сценарии

### Первый chunk — только новые entities
**Given** document с одним chunk (`index=0`), непустой `chunk_text`, пустой `prev_chunk_entities`  
**When** выполняется entity extract  
**Then** LLM возвращает список `{name, summary}` для entities, упомянутых в chunk  
**And** каждый элемент проходит post-validation  
**And** в LLM output нет `id`  

---

### Multi-chunk — carry-over без изменений
**Given** chunk с `index=1`, carry-over содержит уже классифицированную entity «Acme Corp» (`uuid`, name, summary из предыдущего chunk)  
**When** LLM возвращает **пустой** список (name/summary не изменились относительно carry-over)  
**Then** post-validation принимает пустой список  
**And** «Acme Corp» **не** попадает в Step 4 classify — повторная классификация не нужна  
**And** entity остаётся в target entity set текущего chunk через carry-through без LLM (unchanged)  

---

### Multi-chunk — update summary carry-over entity (с id)
**Given** carry-over с uuid, в prompt `{id: "a1b2c3d4", name: "Acme Corp", summary: "Old summary."}`  
**And** `chunk_text` содержит новую информацию об Acme Corp  
**When** LLM возвращает `{id: "a1b2c3d4", name: "Acme Corp", summary: "Updated summary from chunk 2."}`  
**Then** mapper remap `id` → full uuid carry-over  
**And** элемент проходит validation  
**And** результат содержит uuid carry-over entity и обновлённый summary  

---

### Multi-chunk — update по совпадению name без id
**Given** carry-over `{id: "a1b2c3d4", name: "Acme Corp", summary: "Old summary."}` в prompt  
**When** LLM возвращает `{name: "Acme Corp", summary: "Updated summary."}` без `id`  
**Then** post-validation сопоставляет name с carry-over  
**And** элемент проходит validation как update  
**And** результат содержит uuid carry-over entity «Acme Corp»  

---

### Первый chunk — пустой список entities
**Given** chunk с `index=0`, пустой `prev_chunk_entities`  
**When** LLM возвращает по схеме пустой список `[]`  
**Then** post-validation принимает результат  
**And** warnings **не** добавляются  
**And** Step 4 classify получает **только** extract changes (пустой набор)  
**And** unchanged carry-over entities не re-classify  

---

### Reject — дубликат normalized name в batch
**Given** LLM возвращает два элемента с одинаковым normalized name «Acme Corp»  
**When** выполняется post-validation  
**Then** первый элемент принимается  
**And** второй отклоняется с warning  
**And** в результате шага — одна запись  

---

### Новая entity в multi-chunk document
**Given** carry-over с entities из chunk 0, `chunk_text` chunk 1 упоминает новую entity «Beta Labs»  
**When** LLM возвращает `{name: "Beta Labs", summary: "…"}` без `id`  
**Then** элемент проходит validation  
**And** результат не содержит uuid (insert candidate для Step 4)  

---

### Reject — пустой summary
**Given** валидный `chunk_text` и carry-over  
**When** LLM возвращает entity с `summary: "   "`  
**Then** элемент отклоняется  
**And** warning содержит причину (empty summary)  
**And** элемент не попадает в результат шага  

---

### Reject — summary слишком длинный
**Given** LLM возвращает summary длиной 301 символ  
**When** выполняется post-validation  
**Then** элемент отклоняется  
**And** warning указывает превышение лимита 300  

---

### Reject — orphan id
**Given** carry-over без entity с `id` `"deadbeef"`  
**When** LLM возвращает `{id: "deadbeef", name: "X", summary: "…"}`  
**Then** элемент отклоняется  
**And** warning указывает неразрешимый carry-over id  

---

### Reject — пустое name
**Given** LLM возвращает `{name: "  ", summary: "Valid summary."}`  
**When** выполняется post-validation  
**Then** элемент отклоняется  

---

### Record/replay — стабильный fingerprint
**Given** фиксированные `chunk_text`, carry-over и конфиг модели  
**When** unit-тест вызывает entity extract с `ReplayLLMClient`  
**Then** fingerprint запроса совпадает с записанной fixture  
**And** structured output парсится и проходит validation как при record  

---

### Ingest — combined extract удалён
**Given** реализован Step 3  
**When** выполняется `add_document`  
**Then** per-chunk pipeline вызывает entity extract, **не** combined extract  
**And** combined prompt, models и тесты combined extract отсутствуют в кодовой базе  
**And** LLM replay fixtures относятся к entity-extract prompt  

---

## Вне scope

- Step 4 (dev plan): classify entities — candidate retrieval, `insert` | `update` | `unchanged`, `entity_type`, algorithmic target entity set.
- Step 5–6: extract/classify facts (до Step 5 ingest не извлекает facts).
- Step 7: transactional persist refactor, полный carry-over между chunks (combined extract уже удалён на Step 3).
- Algorithmic I7 gates (substring name/summary в chunk) — Step 18 (§6.5.2).
- Persist, embeddings, `MENTIONS`, Neo4j writes.
- Список predicates tenant'а в prompt (нужен на шаге extract facts).
- `reference_time` в prompt entity extract (temporal extraction — Step 11+).
- Integration regression corpus и метрики duplicate rate (Step 10).

## Открытые вопросы

Нет.
