# IMPL: Search — fuzzy FTS rescore, snippet alignment, unified read path

## Ссылка на спецификацию

[`docs/search-fuzzy-fts-rescore/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §7 (read path), §6.6.1 (classify reuse), I8; read path без LLM (§2.4).

**Предпосылка:** Step 8–9 реализованы — hybrid FTS + vector, RRF, cutoff, graph hop, materialize, `KnowledgeBase.search` → `agentmem.search.service.search`.

---

## Зависимости

```bash
uv add rapidfuzz
```

Промпты и `prompt_version` **не** меняются. Record/replay fixtures для этой фичи **не** требуются (read path без LLM).

---

## Дефолты (`agentmem/config.py`)

| Константа | Значение | Назначение |
|-----------|----------|------------|
| `MIN_FUZZY_SCORE` | `0.5` | FTS channel gate, chunks-only absolute cutoff, provenance pick (feature spec). |

Остальные пороги search (`MIN_RRF_SCORE`, `RELATIVE_CUTOFF`, `MIN_VECTOR_SCORE`, …) — без изменений.

---

## Search — чистая логика (`agentmem/search/fuzzy.py`, новый модуль)

| Функция | Контракт |
|---------|----------|
| `fuzzy_token_set_score(query: str, text: str) -> float` | `rapidfuzz.fuzz.token_set_ratio(query, text) / 100.0`, диапазон [0, 1]. Пустой `query` или пустой `text` → `0.0`. |
| `entity_text_for_fuzzy(*, canonical_name: str, aliases: list[str], qualifier: str, summary: str) -> str` | Части в порядке: name → aliases → qualifier → summary. Пустые части пропускать. `aliases` — `" ".join(aliases)` (пробел между alias). Между непустыми частями — один пробел (`" ".join(part for part in parts if part.strip())`). |
| `gate_and_sort_fts_by_fuzzy(hits, *, query: str, text_fn, min_fuzzy_score: float, score_fn, key_fn) -> list` | Для каждого hit: `fs = fuzzy_token_set_score(query, text_fn(hit))`. Исключить если `fs < min_fuzzy_score`. Оставшиеся: обновить score через `score_fn` (channel hit `.score = fs`), sort DESC по fuzzy. **Generic** over channel dataclass / tuple. |
| `build_alignment_snippet(content: str, query: str, snippet_max_chars: int) -> str \| None` | Если `snippet_max_chars <= 0` или `len(content) <= snippet_max_chars` → `None`. Иначе `fuzz.partial_ratio_alignment(query, content)` → `match_start = dest_start`, `match_end = dest_end`. Расширить окно до `snippet_max_chars` символов суммарно (центрировать на span; clamp `[0, len(content)]`). Префикс `...` если `start > 0`, суффикс `...` если `end < len(content)`. |
| `best_chunk_uuid_by_fuzzy(query: str, chunk_contents: dict[str, str], *, fallback_order: list[str]) -> str` | Max `fuzzy_token_set_score(query, content)` по uuid; tie-break — первый в `fallback_order`. Замена `pick_best_provenance_chunk` + Lucene для provenance. |

Unit-тесты: `tests/unit/test_search_fuzzy.py` — score normalization, entity text join, gate/sort, snippet window/ellipsis, provenance pick tie-break.

---

## Search — snippet (`agentmem/search/chunks.py`)

| Изменение | Детали |
|-----------|--------|
| Удалить | `_SNIPPET_STOPWORDS`, `_TOKEN_SPLIT_RE`, `_word_boundary_*`, `_pick_anchor_position`, `_paragraph_aligned_start`, `_build_snippet`. |
| `search_chunks(..., min_fuzzy_score: float)` | После Lucene fetch: для каждого hit `fs = fuzzy_token_set_score(query, content)`; gate `< min_fuzzy_score`; sort DESC; `ChunkHit.score = fs`; `snippet = build_alignment_snippet(...)`. |
| `fts_scores_for_chunks` | **Удалить** (и все импорты). |

Публичный контракт `search_chunks` остаётся модульным (Cypher + tenant); вызывается только из `service.py`, не из pipeline.

---

## Search — FTS channels (`entities.py`, `facts.py`)

| Модуль | Изменение |
|--------|-----------|
| `entities.py` | `_entity_fts_hits` → после fetch вызвать `gate_and_sort_fts_by_fuzzy` с `text_fn` = `entity_text_for_fuzzy(...)` из полей channel hit. **`search_entities_hybrid(..., min_fuzzy_score: float)`** — прокинуть в FTS path. **Удалить** `search_entities` (legacy vector-only). |
| `facts.py` | `_fact_fts_hits` → после hydrate не нужен для fuzzy; fuzzy по `rel.fact` **до** merge: channel `_FactChannelHit` + `gate_and_sort_fts_by_fuzzy` с `text_fn=lambda h: fact_text` (fact text из Cypher или post-hydrate — предпочтительно расширить `_fact_fts_hits` RETURN `rel.fact` для fuzzy без лишнего hydrate). **`search_facts_hybrid(..., min_fuzzy_score: float)`**. **Удалить** `search_facts`. |

Intra-scope RRF (`merge_hybrid_hits`) без изменений алгоритма: FTS rank list уже упорядочен по fuzzy score; `fts_score_fn` читает обновлённый `.score`.

---

## Search — materialize (`materialize.py`)

| Изменение | Детали |
|-----------|--------|
| Provenance pick | Вместо `fts_scores_for_chunks` + `pick_best_provenance_chunk`: один batch-load content для `chunk_uuids` (существующий `_build_source_chunk_hit` MATCH или новый `load_chunk_contents(session, tenant_id, uuids) -> dict[str, str]`), затем `best_chunk_uuid_by_fuzzy(query, contents, fallback_order=provenance_list)`. |
| Snippet | `_build_source_chunk_hit` → `build_alignment_snippet` из `fuzzy.py`. |
| `populate_fact_source_chunks` | `source_chunk.score` — оставить channel/score parent policy Step 9 или `fuzzy` для best chunk (feature spec: provenance по fuzzy; для `source_chunk.score` достаточно fuzzy score выбранного chunk как сейчас Lucene score). |

Сигнатуры `materialize_*` / `populate_*`: добавить `min_fuzzy_score: float` (provenance pick).

---

## Search — orchestrator (`service.py`)

### Новые параметры `search(...)`

| Параметр | Default | Назначение |
|----------|---------|------------|
| `min_fuzzy_score: float \| None` | `None` → `MIN_FUZZY_SCORE` | Feature spec; прокинуть во все FTS gate / chunks-only cutoff / materialize. |
| `materialize_chunk_hits: bool` | `True` | **`False`** для pipeline retrieval (entities/facts/hint): тот же hybrid + cutoff по structured lists, **без** materialize, cross-scope RRF по chunks, `populate_fact_source_chunks`. |

`KnowledgeBase.search` пробрасывает `min_fuzzy_score`; `materialize_chunk_hits` **не** экспонировать публично (только orchestrator + pipeline через `run_search`).

### `effective_min_fuzzy`

```python
effective_min_fuzzy = MIN_FUZZY_SCORE if min_fuzzy_score is None else min_fuzzy_score
```

Валидация в `validate_search_params` (или рядом): `0.0 <= effective_min_fuzzy <= 1.0`.

### Поток (изменения относительно Step 9)

1. Pre-filter — без изменений.
2. Per scope: передать `effective_min_fuzzy` в `search_chunks` / `search_*_hybrid`.
3. **`materialize_chunk_hits is False`:** после intra-scope RRF и list cutoff для `entities` / `facts` — **ранний return** `SearchResults` (пустые `chunks`, без graph hop если scope не содержит entities-only path…).

   **Graph hop:** при `materialize_chunk_hits=False` и `search_scope=["entities"]` — **не** выполнять graph hop (нет materialize / fact pool extension для search UI). Pipeline classify не передаёт facts scope.

4. **`chunks_only`:** `search_chunks` уже вернул fuzzy scores → `apply_list_cutoff(..., min_rrf_score=effective_min_fuzzy, apply_absolute_floor=True, relative_cutoff=RELATIVE_CUTOFF)` — reuse `min_rrf_score` slot как absolute fuzzy floor (комментарий в коде).
5. **`materialize_chunk_hits is True`:** без изменений Step 9 + fuzzy в FTS lists и provenance.

### Unified pipeline entry

Pipeline **не** импортирует `search_entities_hybrid` / `search_facts_hybrid` / `search_chunks`.

| Caller | Вызов |
|--------|--------|
| `classify_entities._vector_entity_candidates` | `run_search(graph, embedder, name, tenant_id=..., search_scope=["entities"], limit=classify_candidate_fetch_limit(k), graph_hop_seed_k=0, materialize_chunk_hits=False)` → `.entities` |
| `classify_facts._vector_fact_candidates` | `search_scope=["facts"]`, те же flags → `.facts` + endpoint filter + `select_classify_candidates` (без изменений) |
| `entity_extract_hint.search_entity_extract_hint` | `search_scope=["entities"], limit=ENTITY_EXTRACT_HINT_SEARCH_LIMIT, graph_hop_seed_k=0, materialize_chunk_hits=False` → `.entities` |

Проброс **`graph: GraphSessionFactory`** в:

- `extract_entities_from_chunk(..., graph: GraphSessionFactory)`
- `classify_entities_from_chunk` / `retrieve_candidates_for_changes` (через `_vector_entity_candidates`)
- `classify_facts_from_chunk` / fact candidates path
- `run_add_document` → уже имеет `graph`; передать в extract/classify

`session: AsyncSession` в classify **сохраняется** для exact/alias graph lookups и транзакции persist; vector/hybrid candidates — отдельная read-сессия через `run_search` (как сейчас отдельные read в hybrid).

---

## Pipeline (`agentmem/pipeline/`)

| Файл | Изменение |
|------|-----------|
| `entity_extract_hint.py` | Убрать прямой `search_entities_hybrid`; принимать `graph`, делегировать `run_search`. |
| `classify_entities.py` | `_vector_entity_candidates` → `run_search`; фильтр `vector_score is not None` и `select_classify_candidates` — без изменений. |
| `classify_facts.py` | Аналогично для facts. |
| `extract_entities.py` | Проброс `graph` в hint search. |
| `ingest.py` | Проброс `graph` в extract/classify вызовы. |

---

## Публичный API (`KnowledgeBase.search`)

| Метод | Изменение |
|-------|-----------|
| `async def search(..., min_fuzzy_score: float \| None = None, ...)` | Новый optional kw-only; делегация в `run_search`. |

Lock / async — без изменений (read без ingest lock).

---

## Merge (`merge.py`)

| Функция | Изменение |
|---------|-----------|
| `pick_best_provenance_chunk` | **Удалить** после перехода materialize на `best_chunk_uuid_by_fuzzy`. |
| `cross_scope_rrf_chunks` | Комментарий: `chunk_fts` ordered DESC by **fuzzy** score (не Lucene). |

---

## Тестирование

| Слой | Файл(ы) | Маркер | Что проверить |
|------|---------|--------|----------------|
| Unit | `tests/unit/test_search_fuzzy.py` | — | fuzzy score, entity text, gate, snippet, provenance pick |
| Unit | `tests/unit/test_search_snippet.py` | — | Переписать на `build_alignment_snippet`; сохранить intent (CEO/CTO/CMO якоря на leadership chunk) |
| Unit | `tests/unit/test_search_merge.py` | — | Убрать/заменить тесты `pick_best_provenance_chunk` если есть |
| Unit | `tests/unit/test_search_entities_hybrid.py` | — | Mock patch path; при необходимости assert fuzzy gate вызывается |
| Integration | `tests/integration/test_search_cutoff.py` | `@pytest.mark.integration` | `test_search_chunks_only_uses_relative_cutoff_on_lucene_scores` → chunks-only scores в [0,1], absolute `min_fuzzy_score`; weak fuzzy отсечён |
| Integration | `tests/integration/test_entity_classify_candidates.py` | integration | Patch target → `run_search` / unified path; `test_entity_classify_hybrid_matches_search_entities_scope` — сравнение с `search(..., scope=["entities"], materialize=False)` через public API |
| Integration | Остальные `test_search_*` | integration | Прогон suite; при падении порогов — обновить assertions (scores, порядок), не record |

### Record/replay

Не требуется. Integration по-прежнему replay embedder на ingest fixtures.

---

## Шаги реализации

- [ ] 1. `uv add rapidfuzz`; `MIN_FUZZY_SCORE` в `config.py`
- [ ] 2. `search/fuzzy.py` + unit `test_search_fuzzy.py`
- [ ] 3. Snippet: `build_alignment_snippet`; обновить `test_search_snippet.py`
- [ ] 4. `search_chunks` — fuzzy gate/sort/score; удалить legacy snippet + `fts_scores_for_chunks`
- [ ] 5. `entities.py` / `facts.py` — fuzzy на FTS channel; удалить `search_entities` / `search_facts`
- [ ] 6. `materialize.py` — fuzzy provenance + alignment snippet
- [ ] 7. `service.py` — `min_fuzzy_score`, `materialize_chunk_hits`, chunks-only cutoff; прокинуть fuzzy
- [ ] 8. `KnowledgeBase.search` — `min_fuzzy_score`
- [ ] 9. Pipeline unified `run_search`; проброс `graph` из ingest; удалить прямые imports hybrid modules
- [ ] 10. Unit: merge, entities hybrid; integration: cutoff + classify alignment + full `pytest -m integration` (локально)
- [ ] 11. Code review (skill `code-review`)

---

## Вне scope

- Новые Neo4j индексы / миграции схемы.
- Параметризация `relative_cutoff` / `min_rrf_score` на `search()` (остаются config defaults).
- Cross-encoder, MMR, expand_adjacent_chunks, temporal `as_of`.
- Перезапись LLM/embeddings fixtures.

## Открытые вопросы

- Нет (feature spec согласован).
