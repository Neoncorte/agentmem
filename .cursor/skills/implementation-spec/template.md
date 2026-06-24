# IMPL: [Название фичи / сущности]

## Ссылка на спецификацию
[`docs/<FEATURE_NAME>/feature-spec.md` или раздел `docs/knowledge-base-specification.md`]

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи
[Метки, ключевые свойства, связи — или «без изменений»]

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Document` / `Chunk` / `Entity` / `Fact` / … | новый / изменён / без изменений | … |

### Индексы и ограничения
[Composite-индексы с `tenant_id` первым; vector/fulltext — или «без изменений»]

### Миграция схемы
[Файл: `agentmem/graph/...` или `migrations/neo4j/NNNN_description.cypher`]
[Кратко: что создаётся / меняется]

---

## Модели (`agentmem/models/`)

### Новые / изменённые Pydantic-модели
[Имя модели — ключевые поля, enum'ы, валидация]

### Ошибки
[Новые или изменённые исключения из `AgentMemError` — поля `tenant_id`, `active_document_uuid` и т.д.]

---

## Graph layer (`agentmem/graph/`)

[Методы принимают и возвращают DTO; каждый запрос с `$tenant_id`.]

| Метод | Назначение |
|-------|------------|
| `async def ...` | … |

### Cypher (ключевые фрагменты)
[Только нетривиальные MATCH/MERGE/CREATE — или «стандартные CRUD, без отдельных фрагментов»]

---

## Pipeline / Search (`agentmem/pipeline/` | `agentmem/search/`)

### Чистая логика (без I/O)
[Функции validate / fuzzy / temporal / normalize — сигнатуры и правила]

### Оркестрация
[Как встраивается в ingest (Extract → Validate → Resolve → Temporal → Persist) или в search (pre-filter → BM25 + vector → RRF → cutoff)]

| Функция / класс | Этап пайплайна | Кратко |
|-----------------|----------------|--------|
| … | extract / validate / resolve / persist / search | … |

### LLM и embeddings (`agentmem/clients/`)
[Нужны ли новые промпты; `prompt_version` (bump при изменении текста); structured output schema]

### Конфигурация (`agentmem/config/`)
[Новые пороги, лимиты, константы — значения по умолчанию из spec]

---

## Публичный API (`agentmem/api/` — `KnowledgeBase`)

| Метод | Вход | Выход | Lock / async |
|-------|------|-------|--------------|
| `async def ...` | … | … | ingest lock / без lock |

[Новые методы или изменения существующих из spec §9]

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/...` | — | нет |
| Replay | `tests/...` | `@pytest.mark.replay` | LLM/embeddings record-replay |
| Integration | `tests/integration/...` | `@pytest.mark.integration` | Docker Neo4j + replay |
| Golden | `tests/golden/...` | `@pytest.mark.golden` | golden corpus YAML |

### Record/replay
[Нужна ли запись fixtures; изменился ли `prompt_version` → локально `AGENTMEM_FIXTURE_MODE=record-missing`]

### Golden (если применимо)
[Новые документы в corpus; ожидания в semantic YAML (`match`, `fact_contains`, `invariants`)]

---

## Шаги реализации

- [ ] 1. Миграция схемы Neo4j и индексы
- [ ] 2. Pydantic-модели и ошибки
- [ ] 3. Graph layer — методы и Cypher
- [ ] 4. Unit-тесты чистой логики
- [ ] 5. Pipeline / search — бизнес-логика
- [ ] 6. Replay-тесты (+ запись fixtures при необходимости)
- [ ] 7. `KnowledgeBase` — wiring, tenant guard, ingest lock
- [ ] 8. Integration-тесты (Neo4j)
- [ ] 9. Golden-тесты (если end-to-end)
- [ ] 10. Прогон: `uv run pytest -m "not integration and not golden"`; при необходимости integration / golden

---

## Вне scope
[Что явно НЕ реализуем в этой итерации — v1 non-goals из coding-guidelines]

## Открытые вопросы
[Нерешённые решения, влияющие на реализацию]
