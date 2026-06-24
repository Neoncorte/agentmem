# IMPL: Phase 0 — Foundation

## Ссылка на спецификацию

[`docs/phase-0-foundation/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §2.2 (I8), §2.3 (I9), §4 (модель данных), §4.3 (индексы), §9 (форма API).

**Принятое уточнение (feature spec > main spec §4.2):** `HAS_CHUNK` связывает `Document` **со всеми** chunks документа; `NEXT_CHUNK` — дополнительная цепочка порядка при `chunk_count > 1`.

---

## Bootstrap проекта (`uv`)

Greenfield — `pyproject.toml` пока нет. Инициализировать uv-пакет, устанавливаемый в editable mode.

| Параметр | Значение |
|----------|----------|
| Имя пакета | `agentmem` |
| Python | `>=3.12` |
| Layout | `agentmem/` (src), `tests/` |

### Runtime-зависимости (`uv add`)

| Пакет | Назначение |
|-------|------------|
| `neo4j` | Async Neo4j driver |
| `pydantic` | Модели, валидация |
| `openai` | OpenAI-compatible transport для LLM и embeddings |

### Dev-зависимости (`uv add --dev`)

| Пакет | Назначение |
|-------|------------|
| `pytest` | Test runner |
| `pytest-asyncio` | Async-тесты (`asyncio_mode = auto`) |
| `testcontainers` | Session-scoped lifecycle Neo4j в pytest (см. § «Test harness») |

Добавить в `[tool.pytest.ini_options]` маркеры: `integration`, `replay`.

### Файлы репозитория (не код)

| Файл | Назначение |
|------|------------|
| `docker-compose.agentmem-test.yml` | Neo4j 5.26.x для ручного запуска и/или pytest-docker; **без named volume** (эфемерный `/data`) |
| `.python-version` | `3.12` |

Образец из `code_samples/docker-compose-neo4jdev.yml`: image `neo4j:5.26.x`, healthcheck на HTTP 7474, Bolt 7687, `NEO4J_AUTH=neo4j/password`. **Не** объявлять persistent volume — каждый прогон с пустой базой.

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

Новых labels сверх core-модели нет. Phase 0 реализует persistence для:

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Document` | новый | `uuid`, `tenant_id`, `title`, `content_type`, `source_type`, `source_actor`, `content_hash`, `ingested_at`, `reference_time`, `metadata`, `status`, `chunk_count` — **без body текста** |
| `Chunk` | новый | `uuid`, `tenant_id`, `document_uuid`, `index`, `chunk_total`, `content`, `metadata` |
| `Entity` | новый | `uuid`, `tenant_id`, `canonical_name`, `summary`, `name_embedding`, `entity_type`, `aliases`, `created_at`, `updated_at` |
| `RELATES_TO` (Fact) | новый | `uuid`, `tenant_id`, `predicate`, `fact`, `fact_embedding`, `fact_hash`, temporal fields, `created_at`, `source_chunk_uuids` (non-empty, I1) |
| `HAS_CHUNK` | новый | `(Document)-[:HAS_CHUNK]->(Chunk)` — **по одному ребру на каждый chunk** |
| `NEXT_CHUNK` | новый | `(Chunk)-[:NEXT_CHUNK]->(Chunk)` — цепочка `0→1→…`; не создаётся при `chunk_count = 1` |

`MENTIONS`, `ALIAS_OF` — не создаются в Phase 0.

### Индексы и ограничения

Все composite keys начинаются с `tenant_id` (I8). Реализация в `agentmem/graph/schema.py`.

| Тип | Имя (предлож.) | Определение | Phase 0 |
|-----|---------------|-------------|---------|
| Unique | `document_content_hash` | `(Document.tenant_id, Document.content_hash)` | да |
| B-tree | `chunk_by_document` | `(Chunk.tenant_id, Chunk.document_uuid, Chunk.index)` | да |
| B-tree | `document_source_type` | `(Document.tenant_id, Document.source_type)` | да |
| B-tree | `document_source_actor` | `(Document.tenant_id, Document.source_actor)` | да |
| B-tree | `entity_aliases` | `(Entity.tenant_id, Entity.aliases)` | да |
| B-tree | `fact_hash` | `(RELATES_TO.tenant_id, RELATES_TO.fact_hash)` | да |
| Vector | `entity_name_embedding` | `Entity.name_embedding`, indexed with `tenant_id`, **similarity: cosine** | да |
| Vector | `fact_embedding` | `RELATES_TO.fact_embedding`, indexed with `tenant_id`, **similarity: cosine** | да |
| Fulltext | `chunk_content` | `Chunk.content` + tenant filter | да |
| Fulltext | `entity_search` | `Entity.canonical_name`, `Entity.aliases`, `Entity.summary` + tenant | да |
| Fulltext | `fact_search` | `RELATES_TO.fact` + tenant | да |

**Размерность векторов:** настраивается при apply schema; default **`1536`**. Параметр `embedding_dimensions: int` передаётся в factory init; DDL vector index использует это значение.

**Promoted keys (`metadata_*` на Document):** отложено — `index_keys` / promotion в Phase 1+. Динамическое создание индексов в Phase 0 нет.

### Миграция схемы

| Файл | Ответственность |
|------|-----------------|
| `agentmem/graph/schema.py` | `async def apply_schema(session, *, embedding_dimensions: int) -> None` |
| `agentmem/graph/driver.py` | Тонкая обёртка над injected `neo4j.AsyncDriver` / session factory |

**Идемпотентность:** `CREATE … IF NOT EXISTS` / проверка через `SHOW INDEXES`. Повторный `apply_schema` на инициализированной БД — no-op. Drop/alter существующих индексов в Phase 0 не делаем.

Точка вызова: factory init вызывает `apply_schema` один раз перед возвратом `KnowledgeBase`.

---

## Модели (`agentmem/models/`)

### Новые / изменённые Pydantic-модели

**Enum'ы:**

```python
class ContentType(str, Enum): MARKDOWN = "markdown"; JSON = "json"
class SourceType(str, Enum): FILE = "file"; USER_MESSAGE = "user_message"; AGENT_MESSAGE = "agent_message"; TOOL_INGEST = "tool_ingest"
class DocumentStatus(str, Enum): PENDING = "pending"; PROCESSING = "processing"; COMPLETED = "completed"; FAILED = "failed"
```

| Модель | Ключевые поля | Примечания |
|--------|---------------|------------|
| `Document` | поля spec §4.1 | `model_config = ConfigDict(frozen=True)` для read |
| `DocumentCreate` | write-поля без `uuid`, `ingested_at` | валидирует `source_actor` при `source_type ∈ {user_message, agent_message}` |
| `DocumentUpdate` | partial metadata / status / title | нельзя задать body text |
| `Chunk` / `ChunkCreate` / `ChunkUpdate` | spec §4.1 | `index` ≥ 0, `chunk_total` ≥ 1 |
| `Entity` / `EntityCreate` / `EntityUpdate` | spec §4.1 | `aliases: list[str] = []`; `name_embedding` optional на create |
| `Fact` | edge DTO: `uuid`, endpoints (`source_entity_uuid`, `target_entity_uuid`), свойства ребра | read shape |
| `FactCreate` | predicate, fact, `source_chunk_uuids: list[str]` (min length 1), optional embeddings/temporal; `source_entity_uuid` MAY equal `target_entity_uuid` (unary self-loop) | валидирует I1 до graph write |
| `FactUpdate` | partial fact text / temporal / append provenance | tenant-scoped |
| `IngestReport` | spec §9.3 | |

Общий helper:

```python
def require_tenant_id(tenant_id: str) -> str:
    """Strip-check non-empty; raise AgentMemValidationError if missing."""
```

### Ошибки (`agentmem/models/errors.py`)

| Исключение | Base | Поля | Когда |
|------------|------|------|-------|
| `AgentMemError` | `Exception` | optional `tenant_id` | base |
| `AgentMemValidationError` | `AgentMemError` | `tenant_id`, message | пустой `tenant_id`, bad source fields, пустой `source_chunk_uuids` |
| `TenantIngestBusyError` | `AgentMemError` | `tenant_id`, `active_document_uuid: str \| None` | второй concurrent `add_document` для того же tenant (I9) |
| `NotFoundError` | `AgentMemError` | `tenant_id`, `resource_type`, `uuid` | CRUD read/delete miss в scope tenant |

---

## Graph layer (`agentmem/graph/`)

Все методы принимают `tenant_id: str` первым аргументом после `session`. Каждый Cypher включает `tenant_id = $tenant_id` на matched nodes/edges (I8). Возвращают Pydantic DTO, не raw `Record`.

| Модуль | Методы |
|--------|--------|
| `documents.py` | `create_document`, `get_document`, `update_document`, `delete_document` |
| `chunks.py` | `create_chunk`, `get_chunk`, `update_chunk`, `delete_chunk`, `list_chunks_for_document` |
| `entities.py` | `create_entity`, `get_entity`, `update_entity`, `delete_entity` |
| `facts.py` | `create_fact`, `get_fact`, `update_fact`, `delete_fact` |
| `chunk_links.py` | `link_document_chunks(document_uuid, chunk_uuids_ordered, tenant_id)` — `HAS_CHUNK` для всех chunks + цепочка `NEXT_CHUNK` при len > 1 |

### Cypher (ключевые фрагменты)

**Create Document**

```cypher
CREATE (d:Document {
  uuid: $uuid,
  tenant_id: $tenant_id,
  ...
})
RETURN d
```

**Get Document (tenant-scoped)**

```cypher
MATCH (d:Document {uuid: $uuid, tenant_id: $tenant_id})
RETURN d
```

**Create Fact (RELATES_TO) с provenance**

```cypher
MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
MATCH (b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
CREATE (a)-[r:RELATES_TO {
  uuid: $fact_uuid,
  tenant_id: $tenant_id,
  predicate: $predicate,
  fact: $fact,
  source_chunk_uuids: $source_chunk_uuids,
  ...
}]->(b)
RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
```

**Link chunks после create**

```cypher
MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
CREATE (d)-[:HAS_CHUNK]->(c)
```

`NEXT_CHUNK` (связь chunk i → i+1):

```cypher
MATCH (c0:Chunk {uuid: $from_uuid, tenant_id: $tenant_id})
MATCH (c1:Chunk {uuid: $to_uuid, tenant_id: $tenant_id})
CREATE (c0)-[:NEXT_CHUNK {index: $to_index}]->(c1)
```

**Delete document (Phase 0 minimal cascade)**

```cypher
MATCH (d:Document {uuid: $uuid, tenant_id: $tenant_id})
OPTIONAL MATCH (d)-[:HAS_CHUNK]->(c:Chunk {tenant_id: $tenant_id})
DETACH DELETE d, c
```

Facts на entities остаются; полная invalidation cascade — поздняя фаза.

**Delete entity (cascade facts)**

При удалении entity удаляются все incident `RELATES_TO` (факты, где entity — source или target):

```cypher
MATCH (e:Entity {uuid: $uuid, tenant_id: $tenant_id})
OPTIONAL MATCH (e)-[r:RELATES_TO {tenant_id: $tenant_id}]-()
DELETE r, e
```

> **Примечание продуктовое:** удаление entity в production-сценариях маловероятно; метод нужен для CRUD completeness и тестов. Cascade по facts — чтобы не оставлять висячие рёбра.

**Uniqueness:** constraint `(tenant_id, content_hash)` — duplicate create → Neo4j constraint error → обернуть в `AgentMemValidationError` с понятным сообщением.

---

## Pipeline / Search

**Вне scope Phase 0** — модули `agentmem/pipeline/` и `agentmem/search/` не создаём.

---

## LLM и embeddings (`agentmem/clients/`)

Один configurable OpenAI-compatible transport (без provider-specific subclasses). Паттерн: `code_samples/openai_json_object_client.py`.

### Протоколы

```python
class LLMClient(Protocol):
    async def complete_json[T: BaseModel](
        self,
        messages: list[ChatMessage],
        response_model: type[T],
        *,
        max_tokens: int | None = None,
    ) -> T: ...

class EmbedderClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
```

### Реализации

| Класс | Файл | Поведение |
|-------|------|-----------|
| `OpenAIJsonObjectClient` | `clients/openai_llm.py` | `response_format={"type": "json_object"}`; JSON schema в system message; Pydantic validate; retry при validation failure (max 3) |
| `OpenAIEmbedderClient` | `clients/openai_embedder.py` | `client.embeddings.create`; ordered vectors |
| `ReplayLLMClient` | `clients/replay_llm.py` | Fingerprint-based fixture load/save |
| `ReplayEmbedderClient` | `clients/replay_embedder.py` | То же для embeddings |

Constructor params (live clients): `api_key`, `base_url`, `model` / `embedding_model`, optional `temperature`, `max_retries`.

**Без** cross_encoder, reranker, `small_model`.

### Record/replay helper

| Файл | Ответственность |
|------|-----------------|
| `agentmem/clients/replay.py` | `fingerprint_request(...)`, `load_fixture`, `save_fixture`; env `AGENTMEM_FIXTURE_MODE` |

Fixtures: `tests/fixtures/llm/`, `tests/fixtures/embeddings/`. `prompt_version` пока нет (нет extraction prompts); fingerprint = model + messages + schema id.

---

## Дефолты (`agentmem/config.py`)

Один модуль с константами библиотеки. Runtime-конфигурация (API key, base URL, model, Neo4j URI) — на стороне caller'а при DI; здесь только defaults, используемые внутри библиотеки, если caller не переопределил параметр.

| Константа | Default | Где используется |
|-----------|---------|------------------|
| `DEFAULT_EMBEDDING_DIMENSIONS` | `1536` | `create_knowledge_base(..., embedding_dimensions=…)` → vector index DDL |
| `LLM_MAX_RETRIES` | `3` | structured output validation retry в LLM client |

Fuzzy/RRF/chunk limits, `prompt_version` — поздние фазы; добавлять в тот же `config.py` по мере появления.

---

## Публичный API (`agentmem/api/` — `KnowledgeBase`)

### Factory (DI entry point)

Паттерн: `code_samples/graphiti_provider.py` — caller передаёт clients и driver; библиотека не читает global settings.

```python
async def create_knowledge_base(
    *,
    driver: AsyncDriver,
    llm_client: LLMClient,
    embedder_client: EmbedderClient,
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
) -> KnowledgeBase:
    """Apply schema, wire dependencies, return ready instance."""
```

Модуль: `agentmem/api/factory.py`. Export из `agentmem/__init__.py`: `KnowledgeBase`, `create_knowledge_base`, public errors.

### `KnowledgeBase`

| Метод | Вход | Выход | Lock |
|-------|------|-------|------|
| `create_document(tenant_id, data: DocumentCreate)` | validated tenant + source rules | `Document` | нет |
| `get_document(tenant_id, uuid)` | | `Document` | нет |
| `update_document(tenant_id, uuid, data: DocumentUpdate)` | | `Document` | нет |
| `delete_document(tenant_id, uuid)` | | `None` | нет |
| `create_chunk(tenant_id, data: ChunkCreate)` | | `Chunk` | нет |
| `get_chunk(tenant_id, uuid)` | | `Chunk` | нет |
| `update_chunk(tenant_id, uuid, data: ChunkUpdate)` | | `Chunk` | нет |
| `delete_chunk(tenant_id, uuid)` | | `None` | нет |
| `link_document_chunks(tenant_id, document_uuid, chunk_uuids: list[str])` | ordered uuids | `None` | нет |
| `create_entity(tenant_id, data: EntityCreate)` | | `Entity` | нет |
| `get_entity(tenant_id, uuid)` | | `Entity` | нет |
| `update_entity(tenant_id, uuid, data: EntityUpdate)` | | `Entity` | нет |
| `delete_entity(tenant_id, uuid)` | cascade incident facts | `None` | нет |
| `create_fact(tenant_id, data: FactCreate)` | non-empty `source_chunk_uuids` | `Fact` | нет |
| `get_fact(tenant_id, uuid)` | | `Fact` | нет |
| `update_fact(tenant_id, uuid, data: FactUpdate)` | | `Fact` | нет |
| `delete_fact(tenant_id, uuid)` | | `None` | нет |
| `add_document(content, *, tenant_id, content_type=..., source_type=..., ...)` | spec §9.1 | `IngestReport` | **ingest lock** |

Внутреннее wiring:

| Компонент | Файл | Роль |
|-----------|------|------|
| `TenantIngestLock` | `agentmem/api/ingest_lock.py` | `dict[str, asyncio.Lock]` + optional `active_document_uuid` per tenant |
| `KnowledgeBase` | `agentmem/api/knowledge_base.py` | CRUD → graph repos; tenant guard |

### Поведение stub `add_document`

1. `require_tenant_id(tenant_id)`
2. Validate `source_type` / `source_actor` (те же правила, что у `DocumentCreate`)
3. **Fail-fast** на lock: если lock для tenant уже занят → сразу `TenantIngestBusyError`, **без ожидания** (не blocking acquire)
4. `try` / `finally`: release lock
5. Return `IngestReport` (`document_uuid=""`, `status="stub"`, counters `0`) — без persist, LLM, chunking

Concurrent ingest для разных tenant'ов: независимые locks. Reads во время ingest: lock не берут.

---

## Тестирование

### Test harness для Neo4j

**Решение:** **testcontainers-python** (`Neo4jContainer` или generic `DockerContainer`).

**Требование feature spec:** контейнер Neo4j стартует автоматически при pytest session и останавливается после неё; без persistent volume; пустая база на прогон.

**GitHub Actions workflow** (минимальный):

```yaml
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --dev
      - run: uv run pytest -m "not integration"
      - run: uv run pytest -m integration
        env:
          AGENTMEM_FIXTURE_MODE: replay
          CI: "true"
```

Docker daemon уже есть на `ubuntu-latest`; отдельный `services: neo4j:` в workflow **не нужен** — lifecycle полностью в `conftest.py` (соответствует feature spec). Образ `neo4j:5.26.2` подтягивается testcontainers при первом прогоне; GHA кэширует Docker layers между runs.

`docker-compose.agentmem-test.yml` остаётся для **ручного** дебага (`docker compose up`), но не участвует в CI path.

### Fixtures (`tests/conftest.py`)

| Fixture | Scope | Поведение |
|---------|-------|-----------|
| `neo4j_container` | session | Старт Neo4j 5.26.x; healthcheck; yield Bolt URI; stop на session end |
| `neo4j_driver` | session | `AsyncGraphDatabase.driver(uri, auth=…)` |
| `knowledge_base` | function | `create_knowledge_base(...)` + schema уже applied |
| `replay_llm`, `replay_embedder` | function | mode из `AGENTMEM_FIXTURE_MODE` (default `replay`) |

Session start: на CI (`CI=true`) assert mode ≠ `record`.

Между integration-тестами: per-test `tenant_id` suffix или wipe query — acceptable для Phase 0 serial tests.

### Матрица тестов

| Слой | Файл(ы) | Маркер | Neo4j | Fixtures |
|------|---------|--------|-------|----------|
| Unit — validation | `tests/unit/test_tenant_guard.py`, `tests/unit/test_document_validation.py`, `tests/unit/test_fact_validation.py` | — | нет | нет |
| Unit — ingest lock | `tests/unit/test_ingest_lock.py` | — | нет | нет |
| Replay — LLM client | `tests/unit/test_openai_llm_replay.py` | `@pytest.mark.replay` | нет | `tests/fixtures/llm/…` |
| Replay — embedder | `tests/unit/test_openai_embedder_replay.py` | `@pytest.mark.replay` | нет | `tests/fixtures/embeddings/…` |
| Integration — schema | `tests/integration/test_schema.py` | `@pytest.mark.integration` | да | нет |
| Integration — document CRUD | `tests/integration/test_document_crud.py` | `@pytest.mark.integration` | да | нет |
| Integration — chunk links | `tests/integration/test_chunk_links.py` | `@pytest.mark.integration` | да | нет |
| Integration — entity/fact CRUD | `tests/integration/test_entity_fact_crud.py` | `@pytest.mark.integration` | да | нет (incl. unary self-loop) |
| Integration — entity delete cascade | `tests/integration/test_entity_delete_cascade.py` | `@pytest.mark.integration` | да | нет |
| Integration — tenant isolation | `tests/integration/test_tenant_isolation.py` | `@pytest.mark.integration` | да | нет |
| Integration — uniqueness | `tests/integration/test_content_hash_unique.py` | `@pytest.mark.integration` | да | нет |
| Integration — ingest lock | `tests/integration/test_ingest_lock.py` | `@pytest.mark.integration` | да | нет |
| Integration — read during ingest | `tests/integration/test_read_during_ingest.py` | `@pytest.mark.integration` | да | нет |

**Regression corpus (~10 docs):** не в Phase 0 — нет полного pipeline ingest.

### Record/replay

Phase 0: replay fixtures только для smoke LLM/embedder clients. Extraction `prompt_version` пока нет.

Локальная запись после изменений client:

```bash
AGENTMEM_FIXTURE_MODE=record-missing uv run pytest -m replay
```

CI: `AGENTMEM_FIXTURE_MODE=replay`; fixture miss → fail.

### Команды

```bash
uv run pytest -m "not integration"
uv run pytest -m integration
```

---

## Шаги реализации

- [ ] 1. **uv project** — init package, runtime + dev deps, pytest config, `.python-version`
- [ ] 2. **Models + errors** — enums, DTOs, `require_tenant_id`, exception hierarchy
- [ ] 3. **Graph driver + schema** — `apply_schema` со всеми индексами §4.3 (idempotent, cosine)
- [ ] 4. **Graph CRUD** — documents, chunks, chunk links, entities, facts (+ entity delete cascade)
- [ ] 5. **Unit tests** — tenant guard, source_actor, fact provenance, ingest lock (in-memory)
- [ ] 6. **LLM + embedder clients** — live OpenAI-compatible + replay wrappers
- [ ] 7. **Replay tests** — minimal LLM/embedding fixtures
- [ ] 8. **Factory + KnowledgeBase** — DI wiring, CRUD facade, `TenantIngestLock` (fail-fast), `add_document` stub
- [ ] 9. **Test harness** — session-scoped Neo4j через testcontainers, conftest, `docker-compose.agentmem-test.yml` для ручного дебага
- [ ] 10. **Integration tests** — сценарии из feature spec
- [ ] 11. **Прогон** — `uv run pytest -m "not integration"`; затем `uv run pytest -m integration`

---

## Вне scope

Chunking, extraction, validation gates, resolve/merge, search, полный pipeline `add_document`, temporal invalidation, regression corpus (~10 docs), external distributed locks, tenant registry, cross_encoder, dialog parsing, metadata `index_keys` promotion, `MENTIONS` edges — см. feature spec.

---

## Решённые вопросы

| # | Вопрос | Решение |
|---|--------|---------|
| 1 | Функция похожести vector index | **`cosine`** |
| 2 | `add_document` stub: ждать lock или fail-fast? | **Fail-fast** — сразу `TenantIngestBusyError`, без blocking |
| 3 | `delete_entity` при существующих facts | **Cascade:** удалять entity вместе со всеми incident `RELATES_TO` (source или target). Практический сценарий удаления entity маловероятен; метод — для CRUD completeness и тестов |
| 4 | Test harness для Neo4j | **testcontainers-python** — lifecycle в `conftest.py`; см. обоснование ниже |
| 5 | Unary facts в CRUD | **Self-loop разрешён:** `create_fact` с `source_entity_uuid == target_entity_uuid`; без отдельной validation (ingestion gates — Phase 1+) |

---

## Приложение: почему testcontainers для GitHub Actions

На `ubuntu-latest` оба варианта (testcontainers и pytest-docker) технически работают: Docker pre-installed, каждый job — изолированная VM, конфликт портов 7687 в CI не актуален.

**testcontainers предпочтительнее для GHA**, потому что:

1. **Один и тот же путь local = CI** — workflow только `uv run pytest -m integration`, без `docker compose up` в YAML и без риска расхождения compose CLI между runner и dev-машиной.
2. **Feature spec** требует auto start/stop в pytest session — testcontainers делает это в fixture; альтернатива `services: neo4j:` в GHA переносит lifecycle в workflow (дублирование или расхождение с локальным прогоном).
3. **Динамические порты** — важны локально (dev Neo4j на 7687); в CI не критичны, но единый conftest проще поддерживать.
4. **Teardown** — context manager testcontainers + Ryuk надёжнее ручного `compose down -v` при падении тестов mid-session.
5. **Self-hosted runners** — если позже несколько job'ов на одной машине, dynamic ports избавляют от port clash (pytest-docker с фиксированными портами — проблема).

**pytest-docker + compose** остаётся разумным для команд, где compose — единственный источник правды; на стандартных GHA-hosted runners преимущество минимально, а локальные port conflicts и split lifecycle остаются.

`docker-compose.agentmem-test.yml` сохраняем для ручного Browser/Bolt дебага, не для CI.

---

## Открытые вопросы

*(нет — все решены)*
