# Phase 0 — Foundation

## Контекст

Phase 0 закладывает структурный фундамент **agentmem** — Python-библиотеки для инкрементального ingestion документов, извлечения сущностей и фактов и гибридного поиска на Neo4j. Последующие фазы строят pipeline ingestion, resolve/merge, темпоральную модель и search поверх этого слоя.

В scope Phase 0 входят: **uv-проект** (минимальная версия Python 3.12), программное применение схемы Neo4j, persistence для Document / Chunk / Entity / Fact, обязательная multi-tenant изоляция на каждом read/write, per-tenant ingest lock на `add_document` (stub), **один** OpenAI-compatible LLM-клиент и embedder (dependency injection при создании KnowledgeBase, по паттерну `graphiti_provider`), dev-зависимости и test harness с **автоматическим** lifecycle контейнера Neo4j.

Chunking, extraction, validation, resolve, merge, search и полный pipeline `add_document` — **не входят** в Phase 0.

---

## Ограничения

**MUST** (обязательно)
- Репозиторий SHALL содержать **uv-managed Python-пакет** с минимальной версией **Python 3.12**, устанавливаемый в editable mode, с runtime-зависимостями для Phase 0 (Neo4j driver, async runtime, OpenAI SDK, structured data validation).
- Репозиторий SHALL содержать **dev-зависимости** и **test harness** для интеграционных тестов (pytest, фикстуры подключения к Neo4j); Neo4j для интеграционных тестов поднимается **автоматически** при старте pytest-сессии и **останавливается** после её завершения (docker-compose / testcontainers по образцу `code_samples/docker-compose-neo4jdev.yml`: Neo4j 5.26.x, healthcheck, Bolt/HTTP порты); **без persistent volume** — каждый прогон с пустой базой.
- Главная точка входа библиотеки (**KnowledgeBase** или эквивалент) SHALL создаваться через **явную инициализацию с dependency injection** — по паттерну `code_samples/graphiti_provider.py`: caller передаёт **LLM client**, **embedder client** и **Neo4j driver**; cross_encoder и отдельная small_model **не используются**.
- SHALL быть **фабричный async-метод инициализации** (аналог `create_graphiti_instance`): собирает KnowledgeBase из переданных зависимостей, **программно применяет схему** (constraints + indices) и возвращает готовый к использованию экземпляр.
- Схема Neo4j SHALL применяться **программно** при инициализации: если схема ещё не создана — создать constraints и indices; повторный вызов idempotent (без порчи уже существующей схемы).
- Каждый persisted **узел** (Document, Chunk, Entity) и каждый **Fact** (ребро `RELATES_TO`) SHALL нести `tenant_id`.
- Каждая read/write-операция SHALL требовать непустой `tenant_id`; без него — validation error до любой записи в граф.
- Каждый graph query SHALL ограничивать данные переданным `tenant_id` — данные других tenant'ов MUST NOT возвращаться и изменяться (инвариант **I8**).
- `tenant_id` — opaque string от клиента; библиотека **не ведёт реестр tenant'ов**, **не проверяет** их существование и **не выбрасывает** `TenantNotFoundError` — это просто поле на нодах и рёбрах плюс обязательный фильтр при чтении.
- Все lookup-, fulltext-, vector- и uniqueness-индексы SHALL быть **tenant-scoped** (composite key начинается с `tenant_id`, см. основную спецификацию §4.3).
- Библиотека SHALL предоставлять **create, read, update, delete** для Document, Chunk, Entity и Fact — всегда scoped by `tenant_id`.
- **`add_document` в Phase 0 — stub:** валидирует `tenant_id` и source-поля, захватывает ingest lock, освобождает lock в `finally`, возвращает минимальный placeholder-результат; **без** chunking, extraction и persist документа.
- **Tenant ingest lock** SHALL сериализовать вызовы `add_document` per `tenant_id`: не более одного активного ingest на tenant (инвариант **I9**).
- Lock захватывается в начале `add_document` и освобождается при завершении, ошибке или rollback.
- Второй concurrent `add_document` для того же `tenant_id` SHALL завершаться **`TenantIngestBusyError`** (с опциональным `active_document_uuid`, если известен).
- Ingest для **разных** `tenant_id` MAY выполняться параллельно.
- Read-операции SHALL NOT брать ingest lock и MAY выполняться параллельно с активным ingest того же tenant.
- Ingest lock v1 — **in-process `asyncio.Lock` per `tenant_id`** (без внешнего lock-сервиса).
- Интеграция с LLM SHALL использовать **один OpenAI-compatible клиент** (по паттерну `code_samples/openai_json_object_client.py`): chat completions через OpenAI SDK, structured output через `response_format: json_object` и валидацию Pydantic-модели; retry при validation failure. Отдельные клиенты под провайдеров (Azure, Ollama, OpenRouter как отдельные классы) **не нужны** — достаточно настраиваемого base URL / API key / model.
- Embeddings SHALL использовать тот же OpenAI-compatible transport (embeddings API того же SDK), без отдельного абстрактного слоя под провайдеров.
- Каждый persisted Fact SHALL иметь **непустой** `source_chunk_uuids` (инвариант **I1**).
- Document SHALL NOT хранить body текста; текст только на Chunk.
- Связи Chunk: **`HAS_CHUNK` от Document ко всем chunks** документа; дополнительно при `chunk_count > 1` — цепочка **`NEXT_CHUNK`** для упорядоченного обхода (0 → 1 → …).
- Document SHALL нести first-class provenance: `source_type`, `source_actor`; для `user_message` / `agent_message` — `source_actor` обязателен при validation.

**MUST NOT** (запрещено)
- Реализовывать chunking, LLM extraction, validation gates, entity/fact resolve, merge, search (поздние фазы).
- Использовать LLM на read path.
- Использовать внешние distributed locks (Redis и т.п.) для ingest в v1.
- Допускать cross-tenant dedup или visibility.
- Хранить body документа на узле Document.
- Парсить dialog turn prefixes (`User:` и т.п.) внутри библиотеки.
- Вводить реестр tenant'ов или `TenantNotFoundError`.
- Делать несколько provider-specific OpenAI-клиентов — достаточно одного configurable клиента.
- Использовать cross_encoder / reranker-клиент (non-goal для agentmem).

**INVARIANTS** (инварианты)
- **I8:** все узлы и Fact-рёбра scoped by `tenant_id`; ни один query не возвращает чужой tenant.
- **I9:** не более одного активного `add_document` per `tenant_id` в одном процессе.
- **I1:** у каждого `RELATES_TO` непустой `source_chunk_uuids`.
- После завершения ingest документа все его chunks имеют одинаковый `chunk_total`, множество `index` = `{0, …, chunk_total − 1}` без пропусков.
- `Document.content_hash` уникален в пределах `(tenant_id, content_hash)`.

---

## Сценарии

### Инициализация uv-проекта
**Given** чистый checkout репозитория agentmem  
**When** разработчик инициализирует uv-проект (Python ≥ 3.12) и устанавливает пакет в editable mode  
**Then** библиотека импортируется  
**And** runtime-зависимости достаточны для Neo4j и OpenAI-compatible API  
**And** dev-зависимости (pytest и test harness) доступны для запуска тестов  

---

### Интеграционный test harness с Neo4j
**Given** настроенный test harness (docker-compose / testcontainers, образ Neo4j 5.26.x, healthcheck)  
**When** разработчик запускает интеграционные тесты (`pytest`)  
**Then** контейнер Neo4j **автоматически стартует** до первого теста  
**And** тесты подключаются к **пустой** базе (без persistent volume), применяют схему программно и выполняют CRUD-сценарии  
**And** по завершении pytest-сессии контейнер **автоматически останавливается**  

---

### Инициализация KnowledgeBase с dependency injection
**Given** готовые LLM client, embedder client и Neo4j driver (созданные caller'ом или тестовыми фикстурами)  
**When** вызывается фабричный async-метод инициализации KnowledgeBase  
**Then** экземпляр собран из переданных зависимостей (без cross_encoder)  
**And** программно применены constraints и indices  
**And** экземпляр готов к CRUD и вызову stub-`add_document`  

---

### Программное создание схемы при первом подключении
**Given** пустая или неинициализированная Neo4j database  
**When** библиотека инициализируется и проверяет схему  
**Then** создаются labels, relationship types, tenant-scoped constraints и indices (§4.3)  
**And** повторная инициализация не ломает существующую схему  

---

### Create и read Document в пределах tenant
**Given** валидный `tenant_id` и метаданные документа (title, content_type, source_type, content_hash, …)  
**When** Document создаётся и читается по uuid с тем же `tenant_id`  
**Then** сохранённые поля совпадают с записанными  
**And** у Document нет property с body текста  

---

### Cross-tenant изоляция при read
**Given** Document существует для `tenant_id = "A"`  
**When** read с `tenant_id = "B"` и тем же document uuid  
**Then** документ не найден  
**And** данные tenant A не exposed  

---

### Цепочка Chunk для multi-chunk документа
**Given** Document с `chunk_count = 3` для tenant  
**When** создаются три Chunk с `index` 0, 1, 2 и `chunk_total = 3`  
**Then** `HAS_CHUNK` связывает Document **со всеми тремя** chunks  
**And** `NEXT_CHUNK` связывает 0 → 1 → 2  
**And** текст хранится в `content` каждого chunk  

---

### Single-chunk документ
**Given** Document с `chunk_count = 1`  
**When** persist одного Chunk  
**Then** есть `HAS_CHUNK` от Document к chunk  
**And** рёбер `NEXT_CHUNK` нет  

---

### CRUD Entity scoped by tenant
**Given** tenant и поля entity (canonical_name, summary, aliases, optional entity_type)  
**When** entity создаётся, обновляется, читается и удаляется с тем же `tenant_id`  
**Then** операции успешны только в scope этого tenant  
**And** то же canonical_name в другом tenant — отдельная нода  

---

### Create Fact с provenance
**Given** два Entity и Chunk uuid в одном tenant  
**When** persist Fact (`RELATES_TO`) с predicate, fact text и непустым `source_chunk_uuids`  
**Then** ребро сохранено с `tenant_id`  
**And** `source_chunk_uuids` непустой  

---

### Create unary Fact (self-loop)
**Given** один Entity и Chunk uuid в одном tenant  
**When** persist Fact с `source_entity_uuid == target_entity_uuid` (unary attribute, e.g. founding year)  
**Then** self-loop `RELATES_TO` сохранено с `tenant_id` и непустым `source_chunk_uuids`  
**And** read по fact uuid возвращает те же endpoint uuid на source и target  

---

### Отклонение Fact без provenance
**Given** валидный tenant и пара entity  
**When** попытка записи Fact с пустым `source_chunk_uuids`  
**Then** validation error  
**And** Fact не создан  

---

### Отклонение операции без tenant_id
**Given** любая persistence- или `add_document`-точка входа  
**When** caller не передал `tenant_id` или передал пустую строку  
**Then** validation error до записи в граф  

---

### Отклонение message source без source_actor
**Given** create/update Document с `source_type` = `user_message` или `agent_message`  
**When** `source_actor` отсутствует или пуст  
**Then** validation error  
**And** Document не persist'ится  

---

### add_document stub
**Given** валидные аргументы `add_document` (включая `tenant_id`)  
**When** вызывается `add_document`  
**Then** выполняется validation входа  
**And** захватывается ingest lock на время вызова  
**And** lock освобождается по завершении  
**And** возвращается минимальный placeholder (без chunking, extraction, persist Document/Chunk)  

---

### Tenant ingest lock — один tenant
**Given** `add_document` in progress для `tenant_id = "T"` и держит lock  
**When** второй `add_document` для того же `tenant_id` до завершения первого  
**Then** `TenantIngestBusyError`  
**And** второй вызов не входит в ingestion  
**And** lock освобождается по завершении первого (success или failure)  

---

### Tenant ingest lock — разные tenant'ы
**Given** `add_document` in progress для `tenant_id = "A"`  
**When** стартует `add_document` для `tenant_id = "B"`  
**Then** оба MAY выполняться параллельно без `TenantIngestBusyError`  

---

### Read во время активного ingest
**Given** `add_document` in progress для tenant  
**When** read (get Document / Entity) для того же `tenant_id`  
**Then** read завершается без ожидания ingest lock  

---

### OpenAI-compatible клиент — structured completion
**Given** настроенные base URL, API key и model  
**When** клиент запрашивает chat completion со structured output (Pydantic-модель)  
**Then** запрос использует `response_format: json_object` и schema hint в system message (паттерн reference sample)  
**And** ответ валидируется против модели; при failure — retry по политике клиента  

---

### OpenAI-compatible embeddings
**Given** настроенные base URL, API key и embedding model  
**When** клиент запрашивает embeddings для списка строк  
**Then** используется embeddings API того же OpenAI-compatible transport  
**And** на каждую строку возвращается вектор float  

---

### Uniqueness по content_hash
**Given** Document уже существует для `(tenant_id, content_hash)`  
**When** попытка создать второй Document с той же парой  
**Then** uniqueness constraint предотвращает дубликат для этого tenant  

---

## Вне scope

- Markdown/JSON normalization, chunking, default chunker (Phase 1–2).
- LLM extraction, deterministic validation, entity/fact resolve, merge, генерация embeddings при ingest (Phase 1–2).
- Persist Document/Chunk внутри `add_document` — только stub (Phase 1).
- Temporal invalidation и `as_of` filters (Phase 3).
- Search: `search_scope` — independent FTS/vector channels (Phase 1); full hybrid FTS (`Entity.summary` incl.) + vector + RRF, provenance materialize, metadata pre-filter (Phase 4).
- `IngestReport`, idempotency skip, `force` re-ingest (Phase 5).
- Async job queue, observability, full regression corpus in CI (Phase 5).
- Полный каскад `delete_document` (§9.1.1) — **Phase 1** (вместе с persist facts/`MENTIONS` при ingest); Phase 0 — только Document + Chunks.
- Predicate ontology (открытый продуктовый вопрос основной спеки).
- Multi-process ingest coordination (ответственность клиента / deployment).
- `ALIAS_OF` graph edges (v1 — inline `aliases[]`).
- Community detection, saga graph, dialog parsing (non-goals).
- Реестр tenant'ов и `TenantNotFoundError`.

---

## Решённые вопросы (бывшие открытые вопросы)

| Вопрос | Решение |
|--------|---------|
| `add_document` в Phase 0 | **Stub:** validation + ingest lock + placeholder; без persist pipeline |
| `TenantNotFoundError` | **Не используется** — `tenant_id` только поле + обязательный фильтр |
| Миграции | **Программно** при init; если схемы нет — создать |
| Python | **≥ 3.12** |
| Dev/test | **В Phase 0:** pytest, test harness; Neo4j auto start/stop при pytest, без volume, пустая база на прогон |
| Инициализация KB | **DI:** LLM client + embedder + Neo4j driver; фабричный async init + apply schema; без cross_encoder |
| HAS_CHUNK | **От Document ко всем chunks**; `NEXT_CHUNK` — дополнительная цепочка порядка |
| Unary facts | **Self-loop** `RELATES_TO` (`source_entity_uuid == target_entity_uuid`); CRUD layer не запрещает; ingestion validation — Phase 1+ |
