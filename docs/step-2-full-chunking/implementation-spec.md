# IMPL: Step 2 — Full chunking

## Ссылка на спецификацию

- [`docs/full-chunking/feature-spec.md`](feature-spec.md)
- [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md) — §4.2 (`Chunk`, `HAS_CHUNK`, `NEXT_CHUNK`), §6.3, §6.1, Step 2 (§13)
- Референс алгоритма (адаптация, не прямой port): `code_samples/chunker.py`, `code_samples/test_chunker.py`

### Сверка референса с feature spec

| Аспект | feature spec | `code_samples/chunker.py` | Решение для agentmem |
|--------|--------------|---------------------------|----------------------|
| Алгоритм | HR → H1/H2/H3 → LLM | идентично | **прямой port** логики |
| `max_chunk_tokens` | 1000 | `_LLM_MAX_TOKENS` = 1000 | **1000** |
| `hr_merge_max_tokens` | 500 | `_HR_MAX_TOKENS` = 500 | **500** |
| Header thresholds | 900 / 700 / 600 | `_H1/H2/H3_MAX_TOKENS` | **как в референсе** |
| Overlap | запрещён | нет overlap | сохранить |
| Token estimate | `len(text)//4` | совпадает | сохранить |
| LLM fallback | да (text splitter) | `_llm_split` | `small_llm_model` на LLM-клиенте |
| Async | MAY (LLM) | `async def chunk` | **`async def chunk_markdown(..., llm_client)`** |
| Dependencies | agentmem | `agentbox`, `litellm` | `LLMClient` + raw completion helper (не litellm напрямую) |

---

## Граф (Neo4j)

### Новые / изменённые узлы и связи

| Элемент | Изменение | Свойства / направление |
|---------|-----------|------------------------|
| `Document` | изменён write path | `chunk_count` = фактическое число chunks (не hardcode `1`) |
| `Chunk` | изменён write path | `index`, `chunk_total`, `content` per draft |
| `HAS_CHUNK` | без изменений семантики | `(Document)-[:HAS_CHUNK]->(Chunk)` для **каждого** chunk документа |
| `NEXT_CHUNK` | используется в ingest | `(Chunk[i])→(Chunk[i+1])`, optional `r.index = i+1` |

### Индексы и ограничения

Без изменений (Phase 0): `(tenant_id, Chunk.document_uuid, Chunk.index)`.

### Миграция схемы

Без изменений.

---

## Модели (`agentmem/models/`)

### Новые / изменённые Pydantic-модели

Без изменений (`ChunkCreate`, `DocumentCreate` уже поддерживают `index`, `chunk_total`, `chunk_count`).

### Ошибки

Без новых типов. Validation:

- normalized empty document → `AgentMemValidationError`

---

## Graph layer (`agentmem/graph/`)

| Метод | Изменение |
|-------|-----------|
| `ingest_persist.persist_ingest_plan` | refactor: поддержка multi-chunk plan или per-chunk append |
| `chunk_links.link_document_chunks` | без изменений | `MERGE (d)-[:HAS_CHUNK]->(c)` для каждого uuid в списке (как Phase 0) |

### Cypher (ключевые фрагменты)

**HAS_CHUNK + NEXT_CHUNK** — как в `chunk_links._link_document_chunks_tx`: `HAS_CHUNK` на каждый chunk; `NEXT_CHUNK` между соседями при `len > 1`.

---

## Pipeline / Search

### Чистая логика — `src/agentmem/pipeline/chunking.py`

Портировать из `code_samples/chunker.py` (шаги 1–2 — sync pure; шаг 3 — async с LLM):

| Функция | Назначение |
|---------|------------|
| `_token_count`, `_has_body`, `_split_at_level` | как в референсе |
| `_greedy_merge`, `_split_sequential` | как в референсе |
| `_chunk_algorithmic(normalized_text) -> list[str]` | HR split, merge@500, header sequential |
| `_llm_split(text, llm_client) -> list[str]` | text splitter; модель = `llm_client.small_llm_model`; fail -> `[text]` |
| `async def chunk_markdown(..., llm_client) -> list[str]` | algorithmic + LLM fallback |
| `async def build_chunk_drafts(..., llm_client) -> list[ChunkDraft]` | drafts with index / chunk_total |

**LLM text splitter:** prompt как `_SPLIT_PROMPT_TEMPLATE` в референсе; plain-text ответ; `LLMClient.complete_text(...)` с **`model=small_llm_model`** (не extraction `model`).

### Оркестрация — `src/agentmem/pipeline/ingest.py`

| Изменение | Детали |
|-----------|--------|
| Убрать Phase 1 guard `len(chunks) != 1` и path `raw_content = chunks[0]` | только `content` → normalize → default chunker |
| Chunking step | `await build_chunk_drafts(normalized, llm_client=...)` |
| `content_hash` | `compute_content_hash(normalized)` **до** split |
| Duplicate check | после hash, **до** chunking: Phase 1 — unique constraint на persist; Step 14 — explicit skip |
| Multi-chunk loop | for each `ChunkDraft`: extract → `build_chunk_persist_plan` → persist |

```
1. ingest lock
2. validate index_keys
3. normalized = normalize_content(content)
4. content_hash = compute_content_hash(normalized)
5. chunk drafts = await build_chunk_drafts(normalized, llm_client)
6. for each draft (sequential): extract → plan → persist txn
7. IngestReport; release lock
```

Duplicate `(tenant_id, content_hash)` на шаге 6 (persist) откатывает txn — chunking/extraction на шагах 5–6 уже выполнены; Step 14 MAY перенести lookup **до** шага 5.

### Multi-chunk persist и откат при hard failure

**Почему не одна txn на весь document:** LLM/embedder между writes; плюс §2.1 — chunk k+1 resolve'ится против графа **после** commit chunk k. Одна длинная Neo4j-тxn через все chunks невозможна.

**Per-chunk write-транзакции** (рекомендуется Step 2):

```
Txn 1 (chunk 0): CREATE Document(chunk_count=N) + Chunk[0] + HAS_CHUNK + entities/facts/MENTIONS
Txn 2..N (chunk i): CREATE Chunk[i] + HAS_CHUNK + NEXT_CHUNK[i-1→i] + entities/facts/MENTIONS
```

| Событие | Что откатывается | Как |
|---------|------------------|-----|
| Ошибка **внутри** txn chunk i (Cypher, constraint) | writes **только этой** txn | Neo4j **automatic rollback** текущей txn |
| Ошибка **до** commit txn 1 | ничего в графе | txn 1 rollback |
| Ошибка **после** commit txn 1..k, до успешного завершения ingest | Document + chunks 0..k−1 уже в графе | **Compensating delete** — см. ниже |
| Soft failure (validation reject item) | — | warnings; ingest **продолжается** |

**Compensating rollback** (hard failure после хотя бы одного успешного chunk-txn):

1. Ingest держит `document_uuid`, присвоенный в txn chunk 0.
2. В `except` (до `release` ingest lock): `await delete_document(tenant_id, document_uuid)` — полный каскад §9.1.1.
3. Проброс исходного исключения caller'у; **`IngestReport` не возвращается**.
4. Entity/fact, затронутые **только** этим ingest, удаляются; merge с pre-existing tenant entities — provenance trim, не hard delete shared facts (как в §9.1.1).

Реализация: `pipeline/ingest.py` — `try/finally` around chunk loop; `except` вызывает `_rollback_ingest_document(graph, tenant_id, document_uuid)` (thin wrapper над graph delete path).

**Single-chunk (N=1):** как Phase 1 — **одна** write-тxn; compensating delete **не нужен** (driver rollback достаточен).

**Integration test:** `test_add_document_multi_chunk_rollback.py` — inject failure on chunk 1; assert Document absent, chunk 0 entities from this ingest gone, pre-existing tenant entity unchanged.

Refactor `IngestPersistPlan` → `MultiChunkIngestPlan` или параметр `is_first_chunk` / `is_last_chunk`:

| Поле / флаг | Chunk 0 | Chunk i>0 |
|-------------|---------|-----------|
| CREATE Document | да | нет |
| UPDATE Document.chunk_count | set at start | — |
| CREATE Chunk | да | да |
| HAS_CHUNK | да (Document→Chunk[i]) | да (Document→Chunk[i]) |
| NEXT_CHUNK from prev | нет | да (или batch `link_document_chunks` после всех CREATE) |
| entities/facts/MENTIONS | да | да |

**Агрегация `IngestReport`:** суммировать counters по всем chunks; `processing_time_ms` — wall clock всего ingest.

**Константы** (`agentmem/config.py`) — только token budgets и prompt version:

```python
MAX_CHUNK_TOKENS = 1000
CHUNK_HR_MERGE_MAX_TOKENS = 500
CHUNK_H1_SPLIT_THRESHOLD = 900
CHUNK_H2_SPLIT_THRESHOLD = 700
CHUNK_H3_SPLIT_THRESHOLD = 600
CHUNK_SPLIT_PROMPT_VERSION = "v1"
```

### LLM и embeddings (`agentmem/clients/`)

| Компонент | Изменение |
|-----------|-----------|
| `LLMClient` (Protocol) | свойство или поле `small_llm_model: str`; метод `complete_text(messages, *, max_tokens?) -> str` |
| `OpenAIJsonObjectClient` | `__init__(..., model: str, small_llm_model: str, ...)`; `complete_json` → `model`; `complete_text` → `small_llm_model` |
| `ReplayLLMClient` | прокинуть `small_llm_model`; fixtures fingerprint включает model id вызова |
| Chunk splitter prompt | `pipeline/prompts/chunk_split.py`; `CHUNK_SPLIT_PROMPT_VERSION` |
| Record/replay | `@pytest.mark.replay` для chunker LLM fallback; отдельные fixtures или тот же store с model в fingerprint |

Multi-chunk ingest → N extraction calls (`model`) + M splitter calls (`small_llm_model`, M = oversized fragments после algorithmic pass).

**Wiring:**

```python
live = OpenAIJsonObjectClient(
    api_key=...,
    model="gpt-4o",                    # extraction
    small_llm_model="gpt-4o-mini",       # chunker fallback
)
kb = KnowledgeBase(graph=..., llm_client=live, embedder_client=...)
# ingest → run_add_document(..., llm_client=kb.llm_client)
```

`create_knowledge_base(...)` — без изменений сигнатуры; caller собирает `LLMClient` с обеими моделями до вызова factory.

### Дефолты (`agentmem/config.py`)

Token budgets и `CHUNK_SPLIT_PROMPT_VERSION` (см. выше). **Имена моделей — только runtime** через `OpenAIJsonObjectClient`, не константы библиотеки.

---

## Публичный API (`KnowledgeBase`)

| Метод / ctor | Изменение |
|--------------|-----------|
| `KnowledgeBase(..., llm_client)` | `llm_client` MUST expose `small_llm_model` для chunker |
| `add_document(content, ...)` | ingest только через default chunker от `content` |
| `create_knowledge_base(..., llm_client)` | caller передаёт клиент с `model` + `small_llm_model` |

Параметр `chunks` из Phase 1 stub **удалить** из `add_document` / `run_add_document` (или оставить с deprecation и игнором — **не** делать; убрать).

Lock / async — без изменений.

---

## Тестирование

| Слой | Файл(ы) | Маркер | Fixtures / Neo4j |
|------|---------|--------|------------------|
| Unit (pure) | `tests/unit/test_chunker.py` | — | порт `code_samples/test_chunker.py`: algorithmic + mocked LLM fallback |
| Unit (replay) | `tests/unit/test_chunker_replay.py` | `@pytest.mark.replay` | splitter LLM fixtures при необходимости |
| Unit (pure) | `tests/unit/test_chunking_drafts.py` | — | `ChunkDraft` indices, `chunk_total` invariant |
| Integration | `tests/integration/test_add_document_multi_chunk.py` | `@pytest.mark.integration` | Neo4j + replay; synthetic long markdown fixture |
| Integration | `tests/integration/test_chunk_links.py` | `@pytest.mark.integration` | regression: multi-chunk — `HAS_CHUNK` count == chunk_count |
| Integration | `tests/integration/test_add_document_multi_chunk_rollback.py` | `@pytest.mark.integration` | failure on chunk 1 → compensating delete; no partial Document |
| Integration | `tests/integration/test_add_document_ingest.py` | `@pytest.mark.integration` | regression: existing single-chunk docs unchanged |

### Record/replay

- Unit: mock LLM для fallback (как референс `test_chunker.py`).
- Integration multi-chunk с LLM fallback: record-missing для splitter + extraction per chunk.
- Существующие single-chunk extraction fixtures **без изменений** если extraction prompt не менялся.

### Integration test — multi-chunk document

Fixture `tests/fixtures/documents/multi_section_long.md` (или programmatic generate in test):

- ≥3 sections with `##` headers, each ~800–1000 tokens (char budget ~3200–4000).
- Assert: `doc.chunk_count >= 2`, indices contiguous, `chunk_total` consistent, `HAS_CHUNK` от Document к каждому chunk, `NEXT_CHUNK` chain, entities extracted from ≥2 chunks.

---

## Шаги реализации

- [ ] 1. `config.py`: token budgets + `CHUNK_SPLIT_PROMPT_VERSION`
- [ ] 2. `pipeline/chunking.py` + `prompts/chunk_split.py`: port референса (algorithmic + LLM fallback)
- [ ] 3. `LLMClient`: `small_llm_model` + `complete_text`; `OpenAIJsonObjectClient` + `ReplayLLMClient`
- [ ] 4. `tests/unit/test_chunker.py` — green (incl. LLM mock cases from reference)
- [ ] 5. `graph/chunk_links.py` — без изменений HAS_CHUNK; ingest persist создаёт/линкует все chunks
- [ ] 6. Refactor `ingest_persist.py` + `ingest.py` — multi-chunk sequential persist + rollback wrapper; убрать `chunks` param
- [ ] 7. `ingest.py`: compensating `_rollback_ingest_document` on hard failure after chunk 0 commit
- [ ] 8. `persist_chunk.py` — accept `chunk_index`, `chunk_total`; skip Document CREATE on i>0
- [ ] 9. Integration: `test_add_document_multi_chunk.py` + rollback test; record-missing LLM fixtures
- [ ] 10. `tests/conftest.py`: `small_llm_model` при создании replay/live LLM client
- [ ] 11. Regression: `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- Steps 3–7 pipeline refactor, carry-over, per-chunk 4-step LLM.
- Caller-supplied pre-chunked fragments.
- Custom chunker interface / DI chunker strategy.
- Runtime-configurable token budgets.
- `expand_adjacent_chunks`, idempotency (Steps 14–16).
