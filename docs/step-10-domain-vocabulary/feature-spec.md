# Domain vocabulary — рекомендуемый словарь типов и предикатов

## Контекст

Библиотека agentmem остаётся **domain-agnostic**: она не встраивает отраслевые онтологии. При ingest LLM назначает `entity_type` и `predicate` по soft vocabulary, накопленной в графе tenant. На **cold start** (пустой или почти пустой граф) модель каждый раз изобретает свои labels (`Service` vs `Solution Area`, `MEMBER_OF` vs `MEMBER_OF_PROGRAM`), что снижает стабильность извлечения и поиска.

Клиент MAY передать при создании экземпляра knowledge base **рекомендуемый словарь домена**: списки типов entities и предикатов facts. Словарь — опциональная подсказка для LLM, не схема данных и не валидация на persist.

Цели доработки:

1. **Extract entities** — мягко повысить recall для типичных для домена категорий сущностей, явно названных в chunk, без ослабления правила «только из текста chunk».
2. **Extract facts** — мягко повысить recall для типичных для домена **связей** между entities target set, явно поддержанных chunk, без назначения `predicate` на extract.
3. **Classify entities / classify facts** — стабилизировать labeling и reuse labels с первого chunk: объединить переданный словарь с vocabulary из графа tenant без изменения существующих формулировок prompt.

Привязка словаря к `tenant_id` **не входит** в фичу: один экземпляр knowledge base — один переданный (или не переданный) словарь; если клиент обслуживает несколько tenant с разными доменами, он создаёт отдельные экземпляры или не передаёт словарь.

---

## Ограничения

**MUST** (обязательно)

### Конфигурация словаря

- При создании knowledge base клиент MAY передать **domain vocabulary** — два независимых опциональных **списка строк** (без per-item метаданных, gloss, описаний):
  - **recommended entity types** — labels для `entity_type` (например `Company`, `Person`, `Publication`, `Service`, `Industry`, `Technology`, `Program`);
  - **recommended predicates** — labels в `SCREAMING_SNAKE_CASE` для facts (например `PROVIDES_SERVICE`, `WORKS_AT`, `PUBLISHED`, `MEMBER_OF`).
- Каждый список MAY быть пустым или опущен; пустой список эквивалентен «не передано» для этого списка.
- Если **оба** списка не переданы (или эквивалентны «не передано»), поведение ingest pipeline и тексты всех затронутых prompts SHALL быть **идентичны текущему** — без дополнительных блоков и без изменения merge vocabulary.

### Extract entities (step entity extract)

- Дополнительный блок в prompt добавляется **только** если передан непустой список **recommended entity types**.
- Блок — **фиксированный шаблон текста** библиотеки с подстановкой переданных labels **через запятую** (plain-text перечисление, **не** JSON-массив); клиент **не** задаёт текст блока и **не** задаёт описание отдельных категорий.
- Смысл блока — **мягкая рекомендация**, не whitelist:
  - когда в chunk **явно названы** discrete entities, типичные для переданных категорий, модель SHOULD рассматривать их как кандидатов на extract;
  - явно указано, что извлекать **любые другие** discrete entities, проходящие существующие ENTITY RULES;
  - рекомендация подчинена правилам «только из текста текущего chunk», «no world knowledge», carry-over policy и post-validation — **без изменения** этих правил.
- Structured output extract **не меняется**: по-прежнему только `{name, summary}` (+ optional `id` для carry-over update); `entity_type` на extract **не** назначается.

### Extract facts (step fact extract)

- Дополнительный блок в prompt добавляется **только** если передан непустой список **recommended predicates**.
- Блок — **фиксированный шаблон текста** библиотеки с подстановкой переданных labels **через запятую** (plain-text перечисление, **не** JSON-массив); клиент **не** задаёт текст блока.
- Смысл блока — **мягкая рекомендация**, не whitelist:
  - когда chunk **явно поддерживает** directed relationships между entities target set, типичные для переданных категорий связей (membership, employment, publication, service provision и т.п.), модель SHOULD рассматривать их как кандидатов на extract;
  - явно указано, что извлекать **любые другие** facts, проходящие существующие FACT RULES;
  - рекомендация подчинена правилам «только из текста chunk», endpoints только из target entity set, carry-over policy и post-validation — **без изменения** этих правил.
- Structured output fact extract **не меняется**: по-прежнему только `{fact, source, target}` (+ optional `id` для carry-over update); **`predicate` на extract не назначается** (как сегодня, rule 9).

### Classify entities (step entity classify)

- Существующие формулировки system/user prompt (включая intro «Known entity types in this tenant …», soft vocabulary, cap-сообщения) **не меняются**.
- Список `entity_types`, подставляемый в prompt, SHALL быть **merge**:
  1. все строки из **recommended entity types** (в порядке, заданном клиентом);
  2. затем distinct `entity_type` из графа tenant (как сегодня — с учётом frequency и cap, если применимо);
  3. дубликаты по exact string match удаляются; рекомендуемый label сохраняет позицию из (1).
- **Cold start** (в графе tenant ещё нет distinct types): если recommended передан — в prompt попадает **только** он (вместо «none yet for this tenant», если список не пуст); если recommended не передан — поведение как сегодня.
- Новые `entity_type`, не входящие в recommended list, по-прежнему **допустимы** (soft vocabulary, не reject на persist).

### Classify facts (step fact classify)

- Существующие формулировки prompt **не меняются**.
- Список `predicates` для prompt SHALL merge по тем же правилам, что и entity types:
  1. recommended predicates (порядок клиента);
  2. distinct predicates из графа tenant (frequency, cap — как сегодня);
  3. dedupe by exact string; recommended first.
- Cold start: если recommended predicates передан и не пуст — только он в блоке vocabulary; иначе — как сегодня.
- Новые predicates вне recommended list **допустимы**.

### Инварианты pipeline

- Domain vocabulary **не** участвует в read path (search), persist validation, dedup gates и candidate retrieval.
- Domain vocabulary **не** записывается в Neo4j как отдельный узел или property.
- Multi-tenancy: merge vocabulary из графа по-прежнему scoped по `tenant_id` текущего ingest; recommended list — глобальный для экземпляра knowledge base (ответственность клиента).

**MUST NOT**

- Требовать domain vocabulary для работы ingest.
- Отклонять entity или fact на persist, если `entity_type` / `predicate` не входит в recommended list.
- Менять тексты ENTITY RULES, FACT RULES, CLASSIFY RULES, OUTPUT DISCIPLINE и intro-блоков classify prompts (кроме **содержимого JSON-списка** vocabulary после merge на classify).
- Добавлять domain vocabulary в prompt, если соответствующий recommended list не передан или пуст.
- Форматировать recommended labels на **entity extract** или **fact extract** как JSON-массив или иной machine-readable список — только comma-separated plain text.
- Принимать от клиента per-label gloss, описания категорий или иной текст prompt помимо двух списков строк.

**INVARIANTS**

- Без переданного vocabulary — byte-level эквивалентность prompt-сборки затронутым шагам **до** фичи (для тех же входных данных графа и chunk).
- Recommended vocabulary — soft hint; emergent labels из графа tenant сохраняются.
- I7 и chunk-only extraction остаются в силе: domain hint не разрешает world knowledge, entities и facts, не поддержанные текстом chunk.

---

## Сценарии

### Happy path — vocabulary передан, cold start, entity extract

**Given** knowledge base создан с recommended entity types `["Company", "Person", "Publication", "Service", "Industry", "Technology", "Program"]`  
**And** tenant graph пуст  
**When** выполняется entity extract для chunk с явными секциями «Industries We Serve» и «Technologies»  
**Then** в prompt присутствует фиксированный блок рекомендации; types перечислены через запятую (не JSON)  
**And** модель MAY извлечь явно названные industry/technology entities наряду с другими valid entities  
**And** post-validation и «только из chunk» применяются без ослабления  

---

### Happy path — vocabulary передан, cold start, fact extract

**Given** knowledge base создан с recommended predicates `["PROVIDES_SERVICE", "MEMBER_OF", "PUBLISHED", "WORKS_AT"]`  
**And** target entity set содержит `Neoncorte Bio` и publication entity из того же chunk  
**When** выполняется fact extract для chunk с явным listing publications и membership programs  
**Then** в prompt присутствует фиксированный блок рекомендации; predicates перечислены через запятую (не JSON)  
**And** модель MAY извлечь явно поддержанные relationships (publication, membership) наряду с другими valid facts  
**And** output **не** содержит поле `predicate`  

---

### Happy path — vocabulary передан, cold start, entity classify

**Given** тот же knowledge base с recommended entity types  
**And** в графе tenant ещё нет distinct `entity_type`  
**When** выполняется entity classify для первого chunk  
**Then** блок «Known entity types in this tenant …» содержит JSON-список recommended types (не «none yet for this tenant»)  
**And** формулировка intro-блока совпадает с текущей (soft vocabulary, not exhaustive / cap-текст при cap)  

---

### Happy path — vocabulary передан, warm graph, merge classify

**Given** recommended entity types `["Company", "Service", "Person"]`  
**And** в графе tenant уже есть types `["Solution Area", "Program", "Company"]` (frequency-sorted для cap)  
**When** выполняется entity classify  
**Then** список в prompt = `["Company", "Service", "Person", "Solution Area", "Program"]` (recommended order first, graph дополняет без дубликата `Company`)  
**And** тексты intro/classify rules не изменены  

---

### Happy path — recommended predicates, fact classify merge

**Given** recommended predicates `["PROVIDES_SERVICE", "MEMBER_OF", "PUBLISHED"]`  
**And** в графе tenant predicates `["PROVIDES_SOLUTION_AREA", "MEMBER_OF_PROGRAM"]`  
**When** выполняется fact classify  
**Then** список predicates в prompt начинается с recommended, затем graph labels без exact duplicates  
**And** модель MAY назначить новый predicate, если ни один не подходит  

---

### Happy path — vocabulary не передан

**Given** knowledge base создан без domain vocabulary (или с пустыми списками)  
**When** выполняется entity extract, fact extract, entity classify или fact classify  
**Then** prompts **идентичны** текущему поведению: нет блоков рекомендаций на extract; classify vocabulary только из графа tenant или «none yet for this tenant»  

---

### Граничный случай — только entity types, без predicates

**Given** переданы только recommended entity types, predicates не переданы  
**When** выполняется fact extract  
**Then** блок рекомендаций на fact extract **отсутствует**  
**And** fact classify prompt **без изменений** относительно текущего (predicates только из графа)  
**And** entity classify использует merge для types  

---

### Граничный случай — только predicates, без entity types

**Given** переданы только recommended predicates  
**When** выполняется entity extract  
**Then** блок рекомендаций на entity extract **отсутствует**  
**When** выполняется fact extract  
**Then** блок рекомендаций с comma-separated predicates **присутствует**  
**And** fact classify merge использует recommended predicates  

---

### Негативный случай — явно не упомянуто в chunk

**Given** recommended entity types включает `Industry`  
**And** chunk **не** содержит явных названий industry entities  
**When** выполняется entity extract  
**Then** модель **не обязана** извлекать industry entities  
**And** пустой или частичный список changes остаётся валидным output  

---

### Негативный случай — relationship не поддержан chunk

**Given** recommended predicates включает `WORKS_AT`  
**And** chunk **не** содержит явной employment/affiliation связи между entities target set  
**When** выполняется fact extract  
**Then** модель **не обязана** извлекать `WORKS_AT`-подобные facts  
**And** пустой или частичный список changes остаётся валидным output  

---

## Вне scope

- Привязка vocabulary к `tenant_id`, document metadata или per-request override внутри одного экземпляра knowledge base.
- Domain vocabulary в **combined extract**.
- Whitelist / reject `entity_type` или `predicate` на persist.
- Синonym maps, нормализация predicates (`PROVIDES_SERVICE` ↔ `PROVIDES_SOLUTION_AREA`) алгоритмически.
- Изменение cap-политики vocabulary (Step 9.1) и search filters.
- Record/replay fixtures и тесты (отдельный этап после implementation spec).

---

## Открытые вопросы

- При cap vocabulary из графа: recommended labels **всегда** входят в prompt целиком, а cap применяется только к graph-derived хвосту — подтвердить?
