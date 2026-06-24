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
| **LLM + Embeddings** | extract, merge assist, entity/fact vectors, query embedding | **Record/replay** реальных ответов → на CI это **unit-тесты** |
| **Graph I/O** | schema, migrations, Cypher, tenant isolation, ingest lock | Integration + Neo4j |
| **End-to-end** | document → graph → search | Golden corpus + Neo4j + LLM/embedding fixtures (replay) |

**Принцип:** внешние модели не мокаются hand-written JSON. Один раз записали реальный inference локально — на CI только replay. Pipeline после модели всегда **настоящий код**.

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

Golden corpus — **~10 реальных документов** из production-like источников. Мини-строки допустимы только в pure unit-тестах validator'а и normalize.

---

## 2. Пирамида тестов

```
              ┌─────────────────────┐
              │     Golden E2E      │  ~10 docs, Neo4j + replay LLM + replay embeddings
              └──────────┬──────────┘
         ┌───────────────┴───────────────┐
         │   Integration (Neo4j)         │  persist, search, tenant, lock (+ replay embed)
         └───────────────┬───────────────┘
    ┌────────────────────┴────────────────────┐
    │  Unit: pure logic                       │
    │  Unit: pipeline + record/replay fixtures│  extract→validate→resolve, search rank
    └─────────────────────────────────────────┘
```

| Уровень | Маркер pytest | Neo4j | LLM / Embeddings | CI |
|---------|---------------|-------|------------------|-----|
| Unit (pure) | *(none)* | нет | нет | да |
| Unit (replay) | `@pytest.mark.replay` | нет | **replay** | да |
| Integration | `@pytest.mark.integration` | да | replay | да |
| Golden | `@pytest.mark.golden` | да | replay | да |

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
    llm/
      extract-v1.2/
        gpt-4.1-mini/
          a3f2....json
    embeddings/
      text-embedding-3-small/
        c4e1....json              # one file per fingerprint (may contain vector[])
    golden/
      documents/
      expected/
      manifest.yaml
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

Hybrid search (BM25 + vector + RRF) тестируется на **записанных** векторах:

- ingest golden doc → embedding fixtures → реальные cosine/RRF scores;
- assertions на **порядок top-K** (uuid или semantic match), cutoff, tenant filter.

Выдуманные `hash(text) → vector` **запрещены** — они не проверяют ranking.

### 3.7. Чего не делаем

- Hand-written `AsyncMock(return_value=...)`.
- Deterministic fake embedder.
- Live inference в любом automated test job.
- Skip при отсутствии API key (тест должен падать или не собираться без fixtures).
- Silent skip при miss fixture.
- Record на CI.

---

## 4. Golden corpus (~10 документов)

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

### 4.2. Expected graph

Семантические assertions, не snapshot uuid:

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
  - no_self_loops
  - all_facts_have_provenance
search:
  query: "who is CTO"
  top_chunks_contain: ["Evgeny Tarasenko", "CTO"]
  top_chunk_uuids_min: 1
```

Search assertions опираются на replay embeddings → **реальный** порядок результатов.

### 4.3. Manifest

```yaml
suites:
  - name: cross_doc
    docs: [doc_05a, doc_05b]
    reset_db: true
```

---

## 5. Neo4j в тестах

Integration и golden — **реальный** Neo4j 5.26+ в Docker, пустая база, `RESET` между suite.

Проверяем: schema, `tenant_id`, chunk chain, provenance, ingest lock, hybrid search с replay vectors.

```bash
docker compose -f docker-compose.agentmem-test.yml up -d neo4j
uv run pytest -m "not integration and not golden"    # pure + replay unit
uv run pytest -m integration
AGENTMEM_FIXTURE_MODE=replay uv run pytest -m golden
```

---

## 6. Unit-тесты

### 6.1. Pure (без fixtures)

Validator, normalize, fuzzy thresholds, temporal logic, fingerprint hash, IngestReport — без Neo4j, без LLM, без embeddings.

### 6.2. Replay unit (`@pytest.mark.replay`)

Pipeline-куски с записанными LLM и embeddings:

- extract → validate → resolve (in-memory graph stub или empty Neo4j optional);
- embedding client возвращает vectors из fixture;
- search rank на in-memory index с replay vectors.

На CI — те же тесты, те же fixtures. Fingerprint miss = fail.

---

## 7. CI policy

### 7.1. PR gate (всё без API keys)

```
make test-unit      # pure + replay
make test-integration
make test-golden    # AGENTMEM_FIXTURE_MODE=replay enforced in conftest
```

### 7.2. Fixture miss = fail

```
Fixture miss (LLM): fingerprint=a3f2…
  prompt_version=extract-v1.3 (expected v1.2 in fixture)
  Local fix:
    AGENTMEM_FIXTURE_MODE=record-missing pytest path/to/test.py
  Then commit tests/fixtures/llm/ and tests/fixtures/embeddings/
```

Аналогично для embedding fixture miss.

### 7.3. PR checklist при смене prompts / embedder / golden docs

1. Локально `record-missing` для затронутых тестов.
2. Review diff fixtures (LLM parsed JSON, embedding dims).
3. Обновить `expected/*.graph.yaml` и search assertions если семантика легитимно изменилась.
4. Один PR: code + fixtures + expected.

---

## 8. Workflow: изменение prompts или embedder

```
1. Edit prompt / bump prompt_version  (или смена embedder model)
2. AGENTMEM_FIXTURE_MODE=record-missing pytest -m "replay or golden"
3. Review diff: tests/fixtures/llm/ + tests/fixtures/embeddings/
4. Update expected/*.graph.yaml if needed
5. Commit everything together
```

---

## 9. Анти-patterns

| Anti-pattern | Почему плохо |
|--------------|--------------|
| Hand-written LLM mock | Тест проверяет фантазию, не pipeline |
| Fake / hash embedder | Не проверяет реальные distances и RRF |
| Live LLM/embed on CI или nightly | Flaky, costly, non-reproducible |
| Skip if no API key | CI silently не ловит regressions |
| Miss fixture → skip | Должен быть fail |
| Snapshot entire Neo4j | Хрупко (uuid, timestamps) |
| Record on CI | Секреты, недетерминизм, не воспроизводимо |

---

## 10. Связь со спецификацией

| Spec | Testing |
|------|---------|
| Invariants I1–I9 | Assert helpers + golden `invariants:` |
| Per-chunk resolve (§6.6) | Replay unit + golden |
| Search без LLM (§7) | Integration/golden с **replay** embeddings |
| Metrics (§11.2) | Golden suite reporter |

---

## 11. Bootstrap (Phase 0)

1. Markers: `replay`, `integration`, `golden`
2. `ReplayLLMClient` + `ReplayEmbedder` + shared fingerprint util
3. `conftest`: CI forces `AGENTMEM_FIXTURE_MODE=replay`; record modes only if not CI
4. `docker-compose.agentmem-test.yml`
5. PoC: 1 doc, 1 LLM fixture, 1 embedding fixture, 1 replay unit test
6. Расширить до ~10 golden docs

---

*Document version: 0.2 — embeddings record/replay only; no live inference in automated tests*
