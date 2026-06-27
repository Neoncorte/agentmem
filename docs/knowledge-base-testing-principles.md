# Принципы тестирования agentmem

> Дополнение к [knowledge-base-specification.md](./knowledge-base-specification.md).  
> Цель: честное, воспроизводимое тестирование **своей** системы — без «моков ради моков» и без live-вызовов к LLM/embeddings на CI.

---

## 1. Философия

### 1.1. Что тестируем

agentmem — pipeline из детерминированных стадий и внешних моделей (LLM, embeddings):

| Слой | Примеры | Как тестируем |
|------|---------|---------------|
| **Pure logic** | normalize, validate, fuzzy score, temporal rules, chunk indexing | Unit-тесты, без I/O, без fixtures |
| **LLM + Embeddings** | extract, merge assist, entity/fact vectors, query embedding | **Record/replay** реальных ответов → unit-тесты с `@pytest.mark.replay` |
| **Graph I/O и E2E** | schema, Cypher, tenant isolation, ingest lock, document → graph → search | **Integration** + Neo4j + те же replay fixtures |

**Принцип:** внешние модели не мокаются hand-written JSON. Один раз записали реальный inference локально — на CI только replay. Pipeline после модели всегда **настоящий код**.

**Record/replay** — не отдельный слой пирамиды, а **механизм** подмены LLM/embeddings в unit- и integration-тестах.

### 1.2. CI vs локальная разработка

| | CI | Локально (разработчик) |
|--|----|------------------------|
| LLM | **replay only**, без API | replay **или** record / record-missing |
| Embeddings | **replay only**, без API | replay **или** record / record-missing |
| Neo4j | test container, пустая БД | то же |
| API keys | **не нужны** | нужны только для record |

**На CI никогда не вызываем LLM и embeddings.** Если fingerprint запроса не совпал с fixture — тест **падает**. Починка: локально перезаписать fixtures (`record-missing`), закоммитить, CI снова green.

**Live-инференс в тестах не существует** — ни на CI, ни nightly, ни «smoke». Единственное место live API — ручной record у разработчика перед коммитом.

### 1.3. Real documents, not toy strings

**~10 реальных документов** из production-like источников — shared fixtures в `tests/fixtures/documents/`. Используются в **integration**-тестах (полный ingest, search, cross-doc сценарии). Мини-строки допустимы только в pure unit-тестах validator'а и normalize.

Отдельного набора тестов «golden» нет: корпус документов и semantic expected YAML — часть integration suite.

---

## 2. Пирамида тестов

```
         ┌─────────────────────────────────────────┐
         │  Integration (Neo4j)                    │
         │  • точечные сценарии (CRUD, tenant, lock)│
         │  • E2E на корпусе ~10 docs + replay     │
         └──────────────────┬──────────────────────┘
    ┌──────────────────────┴──────────────────────┐
    │  Unit: pure logic                             │
    │  Unit: pipeline + record/replay fixtures      │
    └───────────────────────────────────────────────┘
```

| Уровень | Маркер pytest | Neo4j | LLM / Embeddings | CI |
|---------|---------------|-------|------------------|-----|
| Unit (pure) | *(none)* | нет | нет | да |
| Unit (replay) | `@pytest.mark.replay` | нет | **replay** | да |
| Integration | `@pytest.mark.integration` | да | replay (если pipeline/search) | да |

Тесты с `@pytest.mark.replay` — полноценные unit-тесты на CI: реальные ответы моделей из fixtures, нулевая сеть.

---

## 3. Record / Replay (LLM и Embeddings)

Единый механизм для **всех** вызовов к LLM и embedding API.

### 3.1. Идея

1. Локально (после смены prompt, model, embedder или входных данных) — **один реальный inference**.
2. Сохранить контекст запроса и ответ в fixture.
3. На CI и в обычном `pytest` — **только replay**: совпал fingerprint → вернуть записанное; не совпал → **fail**.

Так проверяются реальные расстояния в vector search, реальный parse structured output, реальное поведение gray-zone merge — без сети и без выдуманных векторов.

### 3.2. Fingerprint

Fixture привязан к **содержимому запроса**, не к имени теста.

**LLM:**

```
fingerprint = hash(
    prompt_version,
    model_id,
    temperature,
    structured_schema_id,
    normalized_messages,
)
```

**Embeddings:**

```
fingerprint = hash(
    embedder_model_id,
    dimensions,
    normalized_input_texts,   # ordered list, whitespace-normalized
)
```

Изменился prompt, model, embedder, schema или текст на входе → новый fingerprint → старый fixture не подходит → локально `record-missing` → коммит новых fixtures.

### 3.3. Структура fixtures

```
tests/
  fixtures/
    documents/              # ~10 реальных docs (markdown, json, …)
    expected/               # semantic YAML per doc/suite (optional)
    llm/
      extract-v1.2/
        gpt-4.1-mini/
          a3f2....json
    embeddings/
      text-embedding-3-small/
        c4e1....json        # one file per fingerprint (may contain vector[])
  unit/
  integration/
```

**LLM fixture:**

```json
{
  "meta": {
    "fingerprint": "a3f2…",
    "prompt_version": "extract-v1.2",
    "model": "gpt-4.1-mini",
    "recorded_at": "2026-06-23T12:00:00Z"
  },
  "request": { "messages": [...], "response_format": {...} },
  "response": { "raw": "...", "parsed": {...} }
}
```

**Embedding fixture:**

```json
{
  "meta": {
    "fingerprint": "c4e1…",
    "model": "text-embedding-3-small",
    "dimensions": 1536,
    "recorded_at": "2026-06-23T12:00:00Z"
  },
  "request": { "input": ["Evgeny Tarasenko", "query about CTO"] },
  "response": { "vectors": [[0.012, -0.034, ...], [...]] }
}
```

### 3.4. Режимы (только локально для record)

| Режим | Env | Где | Поведение |
|-------|-----|-----|-----------|
| **Replay** | `AGENTMEM_FIXTURE_MODE=replay` (default) | CI + локально | Hit → return; miss → **fail** |
| **Record** | `AGENTMEM_FIXTURE_MODE=record` | **только локально** | Всегда live → перезаписать fixtures |
| **Record missing** | `AGENTMEM_FIXTURE_MODE=record-missing` | **только локально** | Replay if exists; else live + write |

CI **жёстко** выставляет `AGENTMEM_FIXTURE_MODE=replay`. Попытка record на CI — ошибка конфигурации (assert в conftest).

### 3.5. Gray-zone merge LLM

Тот же record/replay. Batch merge = один fixture на весь batch (messages в fingerprint целиком).

### 3.6. Search и embeddings

Hybrid search (BM25 + vector + RRF) тестируется на **записанных** векторах в integration-тестах:

- ingest doc из корпуса → embedding fixtures → реальные cosine/RRF scores;
- assertions на **порядок top-K** (uuid или semantic match), cutoff, tenant filter.

Выдуманные `hash(text) → vector` **запрещены** — они не проверяют ranking.

### 3.8. Гигиена fixtures (без сирот)

Каждый файл в `tests/fixtures/` должен использоваться хотя бы одним тестом. Сироты появляются после рефакторинга pipeline, удаления тестов, смены fingerprint или замены corpus docs — их нужно **удалять в том же PR**, что и изменение кода.

| Каталог | Критерий «используется» |
|---------|-------------------------|
| `documents/` | Есть `load_document("…")` в `tests/` |
| `expected/` | Есть `load_expected("…")` в `tests/` |
| `llm/`, `embeddings/` | Файл загружается через `load_fixture()` при полном прогоне `pytest` |

Проверка встроена в pytest (`tests/unit/test_zzz_fixture_hygiene.py`, собирается последним):

- documents/expected — на каждом прогоне;
- llm/embeddings — только при **полном** `uv run pytest` (без `-m` и без фильтра по одному файлу).

CI запускает полный suite одной командой.

**Правила:**

- Не добавлять doc/YAML в `fixtures/` без теста, который их загружает.
- После `record-missing` смотреть diff: новые fingerprint — ок; JSON, которые больше не попадают ни в один тест — удалить.
- Удаление/переименование теста → проверить и почистить связанные fixtures.

### 3.9. Чего не делаем

- Hand-written `AsyncMock(return_value=...)`.
- Deterministic fake embedder.
- Live inference в любом automated test job.
- Skip при отсутствии API key (тест должен падать или не собираться без fixtures).
- Silent skip при miss fixture.
- Record на CI.
- Отдельный слой тестов «golden» — корпус документов живёт в fixtures и покрывается integration.

---

## 4. Regression corpus (~10 документов)

Фиксированный набор документов для integration-тестов (не отдельный test runner).

### 4.1. Набор

| # | Сценарий |
|---|----------|
| 1 | Короткий single-chunk |
| 2 | Multi-chunk markdown |
| 3 | JSON-as-text |
| 4 | Duplicate entity names (partial vs full) |
| 5 | Cross-doc same entity |
| 6 | Spelling variant |
| 7 | Temporal succession |
| 8 | Re-ingest idempotency |
| 9 | Tenant isolation |
| 10 | Noisy / edge case (tables, lists) |

Для каждого doc: record LLM/embeddings на этапах pipeline → replay в unit; полный ingest + assert graph/search → integration (`tests/integration/`).

### 4.2. Expected graph (semantic YAML)

Семантические assertions, не snapshot uuid — в `tests/fixtures/expected/` или inline в тесте:

```yaml
entities:
  - match: { canonical_name: "Evgeny Tarasenko" }
    aliases_contain: ["Tarasenko"]
facts:
  - source: "Evgeny Tarasenko"
    target: "Acme Corp"
    predicate: "works_at"
    fact_contains: ["CTO"]
invariants:
  - unary_self_loops_allowed
  - all_facts_have_provenance
search:
  query: "who is CTO"
  top_chunks_contain: ["Evgeny Tarasenko", "CTO"]
  top_chunk_uuids_min: 1
```

Search assertions опираются на replay embeddings → **реальный** порядок результатов.

### 4.3. Организация integration-тестов

- **E2E на корпусе** — те же `@pytest.mark.integration`, doc из `fixtures/documents/`, expected YAML из `fixtures/expected/`.

---

## 5. Neo4j в тестах

Integration — **реальный** Neo4j 5.26+ (testcontainers в pytest session), пустая база, cleanup между тестами/suite.

Проверяем: schema, `tenant_id`, chunk chain, provenance, ingest lock, hybrid search с replay vectors.

```bash
uv run pytest -m "not integration"    # pure + replay unit
uv run pytest -m integration           # Neo4j + replay (включая corpus docs)
```

---

## 6. Unit-тесты

### 6.1. Pure (без fixtures)

Validator, normalize, fuzzy thresholds, temporal logic, fingerprint hash, IngestReport — без Neo4j, без LLM, без embeddings.

### 6.2. Replay unit (`@pytest.mark.replay`)

Pipeline-куски с записанными LLM и embeddings:

- extract → validate → resolve (in-memory graph stub);
- embedding client возвращает vectors из fixture;
- search rank на in-memory index с replay vectors.

На CI — те же тесты, те же fixtures. Fingerprint miss = fail.

---

## 7. Integration-тесты

### 7.1. Точечные сценарии

CRUD, tenant isolation, ingest lock, schema idempotency, uniqueness — синтетические данные, быстрые.

### 7.2. E2E на корпусе документов

Тот же record/replay LLM/embeddings, что и в unit, плюс Neo4j:

- `add_document` на doc из `fixtures/documents/`;
- assert graph по semantic YAML из `fixtures/expected/`;
- assert search (replay query embedding).

Один doc = один integration test file или parametrized suite — не отдельная инфраструктура.

---

## 8. CI policy

### 8.1. PR gate (всё без API keys)

```
make test-unit           # pure + replay  (pytest -m "not integration")
make test-integration    # pytest -m integration
```

`AGENTMEM_FIXTURE_MODE=replay` enforced in conftest.

### 8.2. Fixture miss = fail

```
Fixture miss (LLM): fingerprint=a3f2…
  prompt_version=extract-v1.3 (expected v1.2 in fixture)
  Local fix:
    AGENTMEM_FIXTURE_MODE=record-missing pytest path/to/test.py
  Then commit tests/fixtures/llm/ and tests/fixtures/embeddings/
```

### 8.3. PR checklist при смене prompts / embedder / corpus docs

1. Локально `record-missing` для затронутых тестов.
2. Review diff fixtures (LLM parsed JSON, embedding dims).
3. Полный `uv run pytest` — упадёт на `test_zzz_fixture_hygiene`, если остались сироты; удалить их вручную.
4. Обновить `fixtures/expected/*.yaml` если семантика легитимно изменилась.
5. Один PR: code + fixtures + expected (без неиспользуемых JSON/docs).

---

## 9. Workflow: изменение prompts или embedder

```
1. Edit prompt / bump prompt_version  (или смена embedder model)
2. AGENTMEM_FIXTURE_MODE=record-missing pytest -m "replay or integration"
3. Review diff: tests/fixtures/llm/ + tests/fixtures/embeddings/
4. Полный `uv run pytest` — удалить сироты, если `test_zzz_fixture_hygiene` упал
5. Update fixtures/expected/*.yaml if needed
6. Commit everything together
```

---

## 10. Анти-patterns

| Anti-pattern | Почему плохо |
|--------------|--------------|
| Hand-written LLM mock | Тест проверяет фантазию, not pipeline |
| Fake / hash embedder | Не проверяет реальные distances и RRF |
| Live LLM/embed on CI | Flaky, costly, non-reproducible |
| Skip if no API key | CI silently не ловит regressions |
| Miss fixture → skip | Должен быть fail |
| Snapshot entire Neo4j | Хрупко (uuid, timestamps) |
| Record on CI | Секреты, недетерминизм |
| Отдельный слой «golden» | Дублирует integration + те же fixtures |
| Orphan fixture files | Засоряют repo; маскируют устаревшие pipeline-стадии |

---

## 11. Связь со спецификацией

| Spec | Testing |
|------|---------|
| Invariants I1–I9 | Assert helpers + `invariants:` в expected YAML |
| Per-chunk resolve (§6.6) | Replay unit + integration на corpus docs |
| Search без LLM (§7) | Integration с **replay** embeddings |
| Metrics (§11.2) | Reporter поверх integration corpus (optional) |

---

## 12. Bootstrap (Phase 0)

1. Markers: `replay`, `integration`
2. `ReplayLLMClient` + `ReplayEmbedder` + shared fingerprint util
3. `conftest`: CI forces `AGENTMEM_FIXTURE_MODE=replay`; Neo4j via testcontainers
4. `docker-compose.agentmem-test.yml` — только ручной дебаг
5. PoC: 1 LLM fixture, 1 embedding fixture, 1 replay unit test, 1 integration CRUD test
6. Phase 1+: расширить до ~10 docs в `fixtures/documents/` + integration E2E

---

*Document version: 0.3 — unit + integration only; record/replay as mechanism; regression corpus in fixtures*
