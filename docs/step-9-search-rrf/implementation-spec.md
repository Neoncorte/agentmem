# IMPL: Step 9 — Search: RRF + cutoff + graph hop

## Ссылка на спецификацию

[`docs/step-9-search-rrf/feature-spec.md`](./feature-spec.md) — требования и сценарии.

Сверка с [`docs/knowledge-base-specification.md`](../knowledge-base-specification.md): §7.3–§7.7, §6.6.1 (classify reuse), инварианты I8; read path без LLM (§2.4).

**Предпосылка:** Step 8 реализован — hybrid FTS + vector для entities/facts, metadata pre-filter, materialize в `chunks`, interim ranking (сумма FTS + vector), `FactHit.source_chunk = None`.

---

## Модели (`src/agentmem/models/search.py`)

| Модель / API | Изменение |
|--------------|-----------|
| `FactHit.source_chunk` | Заполняется в Step 9, когда `"facts"` in effective scope; docstring — best provenance chunk (§7.7). |
| Остальные модели | Без изменений полей. |

---

## Дефолты (`src/agentmem/config.py`)

| Константа | Значение | Назначение |
|-----------|----------|------------|
| `RRF_K` | `60` | Константа RRF (§7.4). |
| `MIN_VECTOR_SCORE` | `0.55` | Channel gate для vector rank list. |
| `MIN_RRF_SCORE` | `0.01` | Absolute floor на RRF score (list cutoff). |
| `RELATIVE_CUTOFF` | `0.35` | Relative floor: `score < top1 × relative_cutoff`. |
| `GRAPH_HOP_MAX_EDGES` | `25` | Max `RELATES_TO` edges на один search-запрос. |
| `DEFAULT_GRAPH_HOP_SEED_K` | `3` | Default для `search(..., graph_hop_seed_k=...)`. |

Пороги — library defaults; параметры `search()` в Step 9 не добавляются (кроме `graph_hop_seed_k`).

---

## Graph layer (`src/agentmem/graph/`)

| Метод | Контракт |
|-------|----------|
| `expand_incident_facts(session, *, tenant_id, seed_entity_uuids: list[str], max_edges: int) -> list[GraphHopEdge]` | Tenant-scoped. 1-hop по incident `RELATES_TO` от каждого seed (source **или** target); direction — обе стороны. Возвращает до `max_edges` рёбер **глобально** на запрос (не per seed). Каждый элемент: `fact_uuid`, `seed_entity_uuid`, `source_chunk_uuids`. Сортировка в Cypher — по `fact_uuid` (deterministic); **финальный** порядок и truncate по edge weight — в search layer. При pre-filter: `WHERE ANY(u IN r.source_chunk_uuids WHERE u IN $allowed_chunk_uuids)` (OR-семантика §8.3). |

DTO `GraphHopEdge` — dataclass или TypedDict в `src/agentmem/search/graph_hop.py` (не graph DTO ingest-модели).

### Cypher (ключевой фрагмент)

```cypher
UNWIND $seed_entity_uuids AS seed_uuid
MATCH (e:Entity {uuid: seed_uuid, tenant_id: $tenant_id})
      -[r:RELATES_TO {tenant_id: $tenant_id}]-
      (:Entity {tenant_id: $tenant_id})
WHERE /* optional */ ANY(u IN r.source_chunk_uuids WHERE u IN $allowed_chunk_uuids)
RETURN DISTINCT r.uuid AS fact_uuid,
       seed_uuid AS seed_entity_uuid,
       r.source_chunk_uuids AS source_chunk_uuids
```

Fetch с запасом (`max_edges * len(seeds)` или фиксированный ceiling), dedupe `fact_uuid` в Python, затем rank + truncate top `max_edges` по edge weight.

---

## Search (`src/agentmem/search/`)

### Чистая логика (без I/O) — `merge.py` (+ новые helpers)

| Функция | Контракт |
|---------|----------|
| `rrf_contribution(rank: int, *, k: int = RRF_K) -> float` | 1-based rank → `1 / (k + rank)`. |
| `fuse_rrf_lists(rank_lists: list[list[str]]) -> dict[str, float]` | Несколько упорядоченных списков ключей; один ключ может быть в нескольких lists — **сумма** RRF-вкладов. |
| `merge_hybrid_hits(...)` | **Заменить** суммирование scores на intra-scope RRF. Вход: FTS list + vector list (vector уже после channel gate). Dedupe по `key_fn` — один representative hit на ключ. Два rank list: FTS DESC по `fts_score_fn`, vector DESC по `vector_score_fn`. Итоговый `score` = RRF; `matched_via` — union каналов. **Не** truncate внутри — caller режет после cutoff. |
| `filter_vector_channel(hits, *, score_fn, min_score: float) -> list` | Исключить hits с cosine `< min_score` из vector rank list. |
| `apply_list_cutoff(hits, *, score_fn, min_rrf_score, relative_cutoff, apply_absolute_floor: bool) -> list` | Per-list cutoff: hit исключается если `score < min_rrf_score` (если `apply_absolute_floor`) **или** `score < top1 × relative_cutoff`. Пустой list → пустой list. Sort caller'а сохраняется. |
| `cap_list(hits, limit: int) -> list` | Hard cap `[:limit]` после cutoff. |
| `merge_chunk_hits(direct, materialized)` | Без изменений: dedupe по `chunk_uuid`, union `matched_via`, score не менять при dedupe. |
| `cross_scope_rrf_chunks(...)` | См. ниже. |
| `compute_graph_edge_weights(edges, *, fact_scores: dict[str, float], seed_scores: dict[str, float]) -> list[tuple[GraphHopEdge, float]]` | Edge weight = `fact_scores[fact_uuid]` если fact в hybrid pool; иначе `seed_scores[seed_entity_uuid]`. Tie-break: `( -weight, fact_uuid )` lexicographic. |
| `pick_best_provenance_chunk(...)` | Без изменений. |

**`cross_scope_rrf_chunks`** — сигнатура (pure):

```python
def cross_scope_rrf_chunks(
    *,
    chunk_fts: list[ChunkHit],           # ordered DESC by Lucene score
    entity_chunks: list[tuple[ChunkHit, int]],  # (materialized, entity_rank 1-based)
    fact_chunks: list[tuple[ChunkHit, int]],
    graph_chunks: list[tuple[ChunkHit, int]],  # discovery order → rank
    merged_by_uuid: dict[str, ChunkHit],  # dedupe pool после merge_chunk_hits
    k: int = RRF_K,
) -> list[ChunkHit]:
```

Алгоритм:

1. Построить rank lists (только непустые каналы, присутствующие в effective scope):
   - `chunk-fts`: `[h.chunk_uuid for h in chunk_fts]`
   - `entity-hybrid`: chunk_uuid по позиции parent entity rank
   - `fact-hybrid`: аналогично
   - `graph-hop`: chunk_uuid по discovery rank
2. `fuse_rrf_lists` → `rrf_scores: dict[chunk_uuid, float]`.
3. Для каждого uuid в dedupe pool: `ChunkHit.model_copy(update={"score": rrf_scores[uuid]})`; sort DESC.
4. Если активен **ровно один** chunk-contributing list — **не** вызывать; вернуть hits единственного канала с исходными scores (direct FTS или materialized-only).

**Rank для materialized:** parent `EntityHit` / `FactHit` — позиция **после intra-scope RRF, до list cutoff** (pre-cutoff pool).

### Graph hop — `graph_hop.py`

| Функция | Контракт |
|---------|----------|
| `select_graph_seeds(entity_hits: list[EntityHit], *, graph_hop_seed_k: int, limit: int) -> list[str]` | `effective_k = min(graph_hop_seed_k, limit)`; первые K `entity.uuid` из pre-cutoff entity list (intra-scope RRF order). `graph_hop_seed_k == 0` → `[]`. |
| `merge_graph_facts(hybrid_facts, graph_hydrated, *, edge_weights) -> list[FactHit]` | Dedupe по `fact_uuid`; hybrid entry сохраняет intra-scope RRF score; новый graph-only fact получает `score = edge_weight`, `matched_via += "graph_hop"` (новый канал в matched_via). |

Graph hop **не** выполняется, если `"entities"` not in scope или `graph_hop_seed_k == 0`.

### Materialize — `materialize.py`

| Изменение | Детали |
|-----------|--------|
| `populate_fact_source_chunks(session, *, tenant_id, query, fact_hits, snippet_max_chars) -> list[FactHit]` | Для каждого `FactHit` в финальной fact-выдаче: best provenance chunk (те же правила Step 8), `matched_via` вкл. `"fact_provenance"`. `source_chunk.score` MAY отличаться от parent (parent RRF; chunk — channel/cross-scope score не копируется на source_chunk — score best-chunk FTS или `0.0` / parent по решению реализации; feature spec допускает расхождение). |
| `materialize_*` | Score на materialized chunk до cross-scope RRF = parent hit score (pre-cross-scope); после `cross_scope_rrf_chunks` — обновить scores в dedupe pool. |

Refactor: вынести общий `_build_source_chunk_hit(session, ...)` из дублирования `materialize_fact_hits` / `populate_fact_source_chunks`.

### Hybrid retrieval — `entities.py`, `facts.py`

| Изменение | Детали |
|-----------|--------|
| Channel gate | После `_entity_vector_hits` / `_fact_vector_hits` — `filter_vector_channel(..., min_score=MIN_VECTOR_SCORE)`. FTS — без absolute порога. |
| Merge | `merge_hybrid_hits` (RRF). Retrieval `limit` per channel — как Step 8 (`limit` из search params). |
| Return | Полный RRF-ranked pool **до** list cutoff (не `[:limit]` в merge). |

Export `search_entities_hybrid` / `search_facts_hybrid` — сигнатуры без breaking changes; classify reuse автоматически получает RRF.

### Оркестрация — `service.search`

```
require_tenant_id → validate_search_params(limit, graph_hop_seed_k)
→ resolve_search_scope
→ optional: resolve_allowed_chunk_uuids → empty → early return
→ embed query once if "entities" | "facts" in scope

async with session:
  chunks_fts  = search_chunks(...)           if "chunks" in scope
  entity_pool = search_entities_hybrid(...)  if "entities" in scope
  fact_pool   = search_facts_hybrid(...)       if "facts" in scope

  if "entities" in scope and graph_hop_seed_k > 0:
    seeds = select_graph_seeds(entity_pool, graph_hop_seed_k, limit)
    edges = expand_incident_facts(session, seeds, max_edges=GRAPH_HOP_MAX_EDGES, allowed?)
    weighted = compute_graph_edge_weights(edges, fact_scores, seed_scores)
    graph_facts = hydrate new fact_uuids not in fact_pool (reuse _hydrate_fact_hit)
    fact_pool = merge_graph_facts(fact_pool, graph_facts, edge_weights=weighted)

  total_candidates = len(chunks_fts) + len(entity_pool) + len(fact_pool)

  materialized = []
  if "entities" in scope:
    materialized += materialize_entity_hits(session, entity_pool, ...)
  if "facts" in scope:
    materialized += materialize_fact_hits(session, fact_pool, ...)

  chunk_pool = merge_chunk_hits(chunks_fts, materialized)

  if len(active_chunk_lists) > 1:
    chunks_ranked = cross_scope_rrf_chunks(..., merged_by_uuid=chunk_pool)
  else:
    chunks_ranked = chunk_pool

  chunks_only = scopes == ["chunks"]

  entities_out = cap_list(apply_list_cutoff(entity_pool, apply_absolute_floor=True), limit)
                 if "entities" in scope else []
  facts_out    = cap_list(apply_list_cutoff(fact_pool, apply_absolute_floor=True), limit)
                 if "facts" in scope else []
  chunks_out   = cap_list(apply_list_cutoff(chunks_ranked,
                 apply_absolute_floor=not chunks_only), limit)
                 if chunk_pool else []

  if "facts" in scope:
    facts_out = await populate_fact_source_chunks(session, facts_out, ...)

return SearchResults(chunks=chunks_out, entities=entities_out, facts=facts_out,
                     total_candidates=total_candidates, ...)
```

`active_chunk_lists` — непустые из `{chunk-fts, entity-hybrid, fact-hybrid, graph-hop}` по effective scope.
Materialize и parent ranks для cross-scope RRF — **pre-cutoff** pools (`entity_pool`, `fact_pool`).

**`search_scope=["chunks"]`:** entities/facts/graph/materialize/source_chunk/cross-scope RRF **не** выполняются; chunks — FTS + relative cutoff only.

**`search_scope=["entities", "facts"]`:** без direct chunk-FTS list; cross-scope RRF по entity-hybrid + fact-hybrid (+ graph-hop).

**Validation** (`scope.py` или `service.py`):

| Параметр | Правило |
|----------|---------|
| `limit` | `<= 0` → `AgentMemValidationError` |
| `graph_hop_seed_k` | `< 0` → `AgentMemValidationError`; `0` — graph hop off |

Ingest lock **не** берётся. `center_entity_uuid`, `expand_adjacent_chunks` — no-op.

### Pipeline — classify (`src/agentmem/pipeline/classify_entities.py`)

Без изменений wiring: `search_entities_hybrid` уже используется в Step 8; intra-scope RRF применяется автоматически через обновлённый merge. Classify **не** применяет cutoff, graph hop, cross-scope RRF.

---

## Публичный API (`KnowledgeBase.search`)

| Параметр | Step 9 |
|----------|--------|
| `graph_hop_seed_k: int = DEFAULT_GRAPH_HOP_SEED_K` | Новый; проброс в `service.search`. |
| `limit`, `filters`, `search_scope`, `snippet_max_chars` | Семантика расширена Step 9 pipeline (см. feature spec). |
| Cutoff thresholds | Library defaults из `config.py`; не параметры API. |

---

## Тестирование

| Слой | Файл(ы) | Маркер | Покрытие |
|------|---------|--------|----------|
| Unit | `tests/unit/test_search_merge.py` | — | **Обновить:** RRF intra-scope (не sum); `fuse_rrf_lists`; `filter_vector_channel`; `apply_list_cutoff` (absolute / relative / chunks-only mode); `cross_scope_rrf_chunks` (multi-list + single-list passthrough); `compute_graph_edge_weights`; `select_graph_seeds` |
| Unit | `tests/unit/test_search_graph_hop.py` (новый) | — | edge weight ordering, dedupe graph+hybrid fact, truncate 25 edges |
| Unit | `tests/unit/test_search_validation.py` (новый или в scope) | — | `graph_hop_seed_k < 0`, `limit <= 0` |
| Replay | существующие classify/ingest | `@pytest.mark.replay` | Без новых embed/LLM calls — fixtures не меняются |
| Integration | `tests/integration/test_search_rrf.py` (новый) | `@pytest.mark.integration` | Happy path multi-channel RRF; intra-scope entity RRF vs sum; `FactHit.source_chunk` populated |
| Integration | `tests/integration/test_search_cutoff.py` (новый) | `@pytest.mark.integration` | vector channel gate; relative cutoff; absolute RRF floor; `total_candidates` pre-cutoff |
| Integration | `tests/integration/test_search_graph_hop.py` (новый) | `@pytest.mark.integration` | 1-hop discovery; effective K vs limit; `graph_hop_seed_k=0`; pre-filter; 25-edge cap; tenant isolation |
| Integration | расширить `test_search_scope.py` | `@pytest.mark.integration` | `search_scope=["chunks"]` — relative-only; `["entities","facts"]` — без chunk-FTS list |

### Fixtures / corpus

Расширить `tests/fixtures/documents/` + `expected/`:

| Doc | Назначение |
|-----|------------|
| Multi-channel chunk | Chunk C1 strong FTS; entity E1 → chunk C2 strong vector; fact F1 → C2 strong FTS (RRF boost C2) |
| Graph hop | Entity E seed + fact F только на 1-hop, не в direct fact top |
| Weak vector entity | cosine < 0.55 vs strong entity |
| Many edges | Seed с >25 incident facts (truncate) |

Record/replay: новые integration-сценарии reuse существующий ingest corpus + replay embed fixtures; **новые** JSON fixtures только если добавляются новые ingest-документы.

---

## Шаги реализации

- [ ] 1. `config.py`: RRF / cutoff / graph hop constants
- [ ] 2. Pure logic: RRF merge, channel gate, list cutoff, cross-scope RRF; unit tests
- [ ] 3. Hybrid retrieval: channel gate + RRF в `entities.py` / `facts.py`
- [ ] 4. Graph layer + `graph_hop.py`: expand, weight, merge into fact pool
- [ ] 5. Materialize: `populate_fact_source_chunks`; refactor shared chunk builder
- [ ] 6. `service.search`: orchestration, validation, cutoff order, `total_candidates`
- [ ] 7. `KnowledgeBase.search`: `graph_hop_seed_k`
- [ ] 8. Integration tests + fixtures
- [ ] 9. `uv run pytest -m "not integration"`; `uv run pytest -m integration`

---

## Вне scope

- `center_entity_uuid` graph bias, `expand_adjacent_chunks` (Step 13).
- MMR diversity rerank (§7.4 optional).
- Step 15: `as_of` / event-time filter на graph traversal; temporal fields на `RELATES_TO`.
- Constraint-фильтры: `entity_types`, `entity_uuids`, `predicates`.
- Cutoff / RRF thresholds как параметры `search()` (library defaults достаточно).
- Regression corpus / P@5 eval (Steps 10, 14).

## Открытые вопросы

Нет.
