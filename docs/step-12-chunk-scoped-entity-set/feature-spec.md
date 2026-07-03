# Step 12 — Chunk-scoped target entity set

## Контекст

Сейчас **target entity set** chunk'а document растёт монотонно: entities из предыдущего chunk переносятся в следующий автоматически (carry-through), даже если текущий chunk их не упоминает. На **fact extract** попадает весь накопленный target set, а не только сущности, имеющие отношение к тексту текущего chunk.

Step 11 добавил в prompt entity extract **search-hint** из графа tenant, но extract по-прежнему возвращает **только delta** относительно carry-over; hint-entities без «изменения» summary не попадают в classify и теряются. Одновременно delta-only семантика конфликтует с целью hint: связать упоминание в chunk с уже известным uuid графа.

**Цель Step 12:** на выходе entity-pipeline chunk'а target entity set SHALL содержать **только сущности, относящиеся к текущему chunk** — новые, обновлённые и pass-through (без изменения полей), но **не** entities из прошлых chunk'ов или графа, которые chunk не затрагивает. Тогда fact extract получает релевантный набор endpoints и не тянет «хвост» document-level carry-over.

Для этого меняется **structured output** entity extract (явные `action`) и **разделение ответственности** между extract и classify: extract отдаёт полный chunk-relevant набор с уже известными `id`; classify обрабатывает **только новые** entities (insert) на дубликаты и merge с графом.

---

## Ограничения

**MUST**

- **Chunk relevance** — единственный критерий включения entity в target set chunk'а: сущность **явно упомянута** в содержании текущего chunk (I7). Критерий опирается **только на семантическое содержание** `chunk_text`; разметка и формат документа (таблицы, заголовки, списки, markdown и т.п.) **не** влияют на решение — важен факт упоминания в тексте chunk, а не то, в какой структурной роли оно стоит. Косвенные связи, world knowledge и «была в прошлом chunk» **не** достаточны.
- **Не включать** entity из carry-over hint, если она **не** упомянута в текущем chunk.
- **Entity extract** SHALL возвращать **полный chunk-relevant** набор entity changes — не delta-only. Пустой output допустим **только** если chunk не содержит извлекаемых entities.
- **Structured output entity extract** — каждый элемент с явным `action`:

  | `action` | Поля | Смысл |
  |----------|------|--------|
  | `unchanged` | `id` (обяз.), `action: "unchanged"` | Упоминание в chunk; name/summary **не** меняются относительно carry-over/hint |
  | `update` | `id` (обяз.), `action: "update"`, опционально `name`, `summary` | Упоминание в chunk; обновить **только** переданные поля |
  | `insert` | `name`, `summary` (обяз.), **без** `id` | Новая entity, явно упомянутая в chunk |

  Примеры:

  ```json
  { "id": "12345", "action": "unchanged" }
  ```

  ```json
  { "id": "23456", "action": "update", "summary": "New summary for entity" }
  ```

  ```json
  { "name": "Entity name", "summary": "Entity summary" }
  ```

- **Summary policy (extract):** `summary` в output — **новое полное** описание entity, которое **заменяет** предыдущее (из carry-over/hint или графа), а не chunk-only delta. Ограничение длины — **одна** константа на полный summary (тот же лимит, что для entity summary в pipeline).
- **Classify** SHALL получать на вход **только** элементы extract с `action: "insert"`. Задача classify — проверка на дубликаты с графом tenant, merge при совпадении; на выходе — классифицированные новые entities (`insert` / `update` / `unchanged` с присвоенным uuid).
- **Target entity set** chunk'а = объединение без дубликатов по uuid:
  1. **unchanged** из extract — uuid, name, summary и `entity_type` из carry-over/hint as-is, без LLM classify;
  2. **update** из extract — uuid из `id`; итоговые `name` / `summary` = merge переданных полей с текущими значениями carry-over/hint (непереданные поля сохраняются); `entity_type` из carry-over/hint без изменений, без LLM classify; при смене canonical name прежнее имя переносится в `aliases` на этапе **persist** (как для update после classify сегодня);
  3. **результаты classify** для insert-элементов extract (`entity_type` назначается на classify).
- **`prev_chunk_entities`** — вход **только** entity extract: участвует в сборке carry-over hint (Step 11), prompt, short-id mapper и post-validation extract. **Не** передаётся в classify, fact extract, persist и прочие шаги chunk pipeline.
- **Между chunk'ами** document сохраняется target entity set предыдущего chunk (chunk-scoped); на следующем chunk это значение подаётся в extract **только** как часть carry-over hint. Автоматический carry-through нерелевантных entities **отсутствует**.
- **Downstream** (classify merge, fact extract, persist) опирается **только** на target entity set **текущего** chunk — результат merge extract (`unchanged` / `update`) и classify (insert), без отдельного потока `prev_chunk_entities`.
- **Fact extract** SHALL получать target entity set **только** chunk-scoped по Step 12; carry-over facts по-прежнему document-level (отдельная политика Step 5/6).
- Hint search (Step 11): `limit=10` на search-часть; hybrid search SHALL возвращать не более `limit` hits.
- Post-validation extract: `id` MUST resolve в carry-over hint; `insert` без `id`; `unchanged` без лишних полей; `update` — хотя бы одно из `name` / `summary`; I7 для новых и изменённых полей.
- **`entity_type`:** structured output entity extract **не** содержит `entity_type`. Для `unchanged` / `update` — берётся из carry-over/hint (у существующих entity тип уже известен). Для новых entities — assign **только** на classify (insert-ветка).
- **Prompt entity extract** SHALL отражать актуальную семантику carry-over block (Step 11): JSON объединяет entities из **предыдущего chunk** document и **search-hint** графа tenant; формулировки system/user message и rules **не** должны описывать block как «только из предыдущего chunk» — wording и rules согласованы с тремя `action` и полным chunk-relevant output.

**INVARIANTS**

- I7, I8 — без ослабления.
- Multi-tenancy, tenant ingest lock, chunk-first pipeline — без изменений.
- `prev_chunk_entities` и search-hint — **только** контекст entity extract; в classify / fact extract / target set downstream **не** прокидываются как отдельное состояние.

---

## Сценарии

### Первый chunk, warm graph, упоминание hint-entity
**Given** `index=0`, пустой `prev_chunk_entities`; в графе tenant есть «NVIDIA Inception»; chunk явно упоминает «NVIDIA Inception» и «Neoncorte Bio» (новая для document)  
**When** entity extract → classify  
**Then** extract output = `{NVIDIA Inception, action: unchanged, id из hint}` + `{Neoncorte Bio, action: insert, name, summary}`  
**And** classify получает только insert Neoncorte Bio  
**And** target set = {NVIDIA Inception (unchanged), Neoncorte Bio (после classify)}  
**And** hint-entities, не упомянутые в chunk, **не** в output  

---

### Первый chunk, hint в carry-over, LLM вернула неполный набор — исправленное поведение
**Given** carry-over hint содержит 10 entities из графа; chunk упоминает «Neoncorte Bio» (новая) и ещё 2 hint-entities без изменения полей  
**When** entity extract → classify  
**Then** extract output включает **все** упомянутые в chunk entities: insert для Neoncorte Bio, unchanged с `id` для двух hint-entities  
**And** classify обрабатывает только insert  
**And** неупомянутые hint-entries не попадают в output  

---

### Multi-chunk: drop нерелевантного carry-through
**Given** chunk 0 target set = {Acme Corp, North America Ops}; chunk 1 **не** упоминает North America Ops, упоминает Acme Corp и новую «European Expansion»  
**When** pipeline chunk 1  
**Then** extract output = unchanged Acme Corp + insert European Expansion  
**And** target set chunk 1 = {Acme Corp, European Expansion}  
**And** North America Ops **отсутствует**  

---

### Multi-chunk: pass-through упомянутой prev-entity
**Given** chunk 0 target set = {Acme Corp} (сохранён для extract chunk 1); chunk 1 упоминает Acme Corp без новых фактов о ней  
**When** entity extract  
**Then** Acme Corp в output как `{id, action: "unchanged"}` (id из carry-over hint, куда вошёл target set chunk 0)  
**And** classify не вызывается для Acme Corp (нет insert)  
**And** entity остаётся в target set chunk 1 с прежними name/summary  

---

### Update summary из chunk
**Given** «Acme Corp» в hint/prev с summary S0; chunk даёт новые факты → LLM формирует полное summary S1  
**When** entity extract  
**Then** output = `{id, action: "update", summary: S1}` (name может отсутствовать, если не меняется)  
**And** target set Acme Corp имеет summary S1 (замена S0, не merge delta)  
**And** classify не участвует  

---

### Update name без summary
**Given** entity в carry-over hint / графе с canonical name «ACME»; chunk использует «Acme Corporation»  
**When** entity extract → persist  
**Then** output extract = `{id, action: "update", name: "Acme Corporation"}` без обязательного `summary`  
**And** target set: canonical name = «Acme Corporation», summary из carry-over сохранён  
**And** classify не участвует  
**And** при persist: entity update; прежний canonical name «ACME» попадает в `aliases` (если ещё не там)  

---

### Classify только для insert
**Given** extract output: 2× unchanged, 1× update, 3× insert  
**When** classify  
**Then** на вход classify — ровно 3 insert-элемента; `prev_chunk_entities` на classify **не** передаётся  
**And** unchanged и update резолвятся детерминированно из extract + carry-over hint (контекст extract)  
**And** target set = 2 unchanged + 1 update + до 3 результатов classify (с учётом merge дубликатов)  

---

### Fact extract получает chunk-scoped set
**Given** target set chunk N = {A, B} (только упомянутые в chunk N)  
**When** fact extract  
**Then** в prompt target entities только {A, B}  
**And** facts не ссылаются на entities из chunk N−1, не упомянутые в chunk N  

---

### Hint limit 10
**Given** hybrid search вернул бы >10 уникальных hits  
**When** hint search  
**Then** в carry-over hint попадает не более 10 search-hits (плюс prev без обрезки)  

---

### Chunk без entities
**Given** chunk — служебный текст без именованных entities  
**When** entity extract  
**Then** output пуст  
**And** target set chunk пуст (или минимален по I7)  
**And** classify не вызывается (нет insert)  

---

## Вне scope

- Chunk-scoped **fact** carry-over (target fact set остаётся document-level до отдельной фичи).
- Изменение candidate retrieval classify (кроме сужения входа до insert), fact classify, persist semantics, search API.
- Детерминированный substring-gate I7 на post-validation (eval Step 18).
- Metadata pre-filter для hint search.
- Изменение structured output **classify** (формат ответа classify остаётся как сегодня; `entity_type` по-прежнему на classify).
