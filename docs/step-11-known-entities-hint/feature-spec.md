# Step 11 — Known-entities hint в entity extract

## Контекст

На шаге **entity extract** carry-over в prompt подсказывает LLM известные entities (`{id, name, summary}`) для **updates**. Сейчас туда попадает только target set **предыдущего chunk** document. E2e: chunk упоминает entities из графа tenant (другой document, warm graph на первом chunk), но без `id` модель чаще делает insert → дубликаты на classify.

**Решение:** перед LLM call entity extract — tenant-scoped entity search по `chunk_text`; до 10 hits объединить с `prev_chunk_entities` (dedupe по uuid) и подставить в **тот же** JSON carry-over block. Тексты prompt, structured output, I7 — без изменений.

---

## Ограничения

**MUST**

- Только шаг **entity extract**; hint search **перед** LLM call, для каждого chunk (`index=0` включительно).
- **Два набора** (не смешивать pipeline-state с prompt-hint):
  - **`prev_chunk_entities`** — как сегодня; в classify, target entity set, fact extract **без изменений**;
  - **carry-over hint** — `prev_chunk_entities` ∪ search hits → prompt, short id mapper, post-validation **только** на entity extract.
- **Hint search** — read path scope `entities` (как `search` / classify retrieval, Steps 8–9):
  - `tenant_id` ingest; query = полный `chunk_text` **без truncate**;
  - `search_scope=["entities"]`, `limit=10`, `filters` не заданы;
  - без LLM; ошибка Neo4j/read path — **fail**, как у любого graph read в ingest.
- **Сборка hint:**
  - порядок: сначала `prev_chunk_entities`, затем search hits, не уже в базе;
  - dedupe по `uuid`; при конфликте — запись из **`prev_chunk_entities`** (name/summary);
  - формат prompt: `{id, name, summary}`; id = short uuid;
  - из prev — name/summary in-memory; из search only — canonical_name + summary из графа (пустой summary допустим);
  - `limit=10` только на search-часть; prev chunk **не** обрезается.
- Search-hits **не** попадают в `prev_chunk_entities` / target set, пока не пройдут extract change → classify.
- Тексты entity extract prompt **не** меняются — только JSON-массив carry-over (больше записей или прежний placeholder при пустом hint).

**MUST NOT**

- Менять prompt-формулировки, structured output schema, gates post-validation (кроме carry-over reference / mapper на объединённый hint).
- Ослаблять I7; применять `SearchFilters`; scopes `chunks` / `facts`; degrade при ошибке search.

**INVARIANTS**

- I7, I8; hint — только для updates, новые entities — из текста chunk.

---

## Сценарии

### Warm graph, первый chunk
**Given** `index=0`, пустой `prev_chunk_entities`; в графе tenant есть «NVIDIA Inception»; chunk упоминает её  
**When** entity extract  
**Then** carry-over JSON содержит entity с short `id` из графа  
**And** post-validation resolve optional `id` / name-match по hint  

---

### Merge prev chunk + search
**Given** `prev_chunk_entities` = [Neoncorte Bio]; search возвращает [Nikolay Russkikh, NVIDIA Inception]  
**When** entity extract  
**Then** carry-over hint = [Neoncorte Bio, Nikolay Russkikh, NVIDIA Inception]  
**And** в classify уходит **прежний** `prev_chunk_entities` (только Neoncorte Bio)  

---

### Dedupe — uuid в обоих наборах
**Given** «Neoncorte Bio» в `prev_chunk_entities` и в search hits (другой summary в графе)  
**When** сборка hint  
**Then** одна запись; name/summary из `prev_chunk_entities`  

---

### Search пуст или cold start
**Given** hint search вернул [] (пустой граф или нет matches)  
**When** entity extract  
**Then** carry-over hint = `prev_chunk_entities` или placeholder «none» при пустом обоих  

---

### Limit 10 только на search
**Given** `prev_chunk_entities` = 15 entities; search = 10 hits, 2 уже в prev  
**When** сборка hint  
**Then** 15 + 8 = 23 unique записи в JSON  

---

### Hint не ослабляет I7
**Given** search вернул «Acme Corp», не упомянутую в chunk  
**When** LLM возвращает [] или только entities из chunk  
**Then** результат валиден  

---

## Вне scope

- Hint на fact extract / entity classify; изменение classify candidate retrieval.
- Metadata pre-filter hint search; изменение public `search` API.
- Persist, schema, fixtures/тесты (после implementation spec).

## Открытые вопросы

Нет.
