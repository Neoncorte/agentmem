# Step 7 — Transactional persist refactor

## Контекст

Steps 3–6 реализуют четырёхшаговый LLM-pipeline per chunk (extract entities → dedup/classify entities → extract facts → dedup/classify facts) и in-memory **target sets**. Step 7 подключает **полный persist** результатов classify в Neo4j: одна write-транзакция на chunk после всех LLM-шагов (§6.6.2), carry-over target sets между chunks одного document, batch embeddings, `MENTIONS`.

---

## Ограничения

**MUST** (обязательно)

### Ingest pipeline

- `add_document` SHALL для **каждого** chunk **последовательно**: Steps 3 → 4 → 5 → 6 (LLM) → **persist** (Neo4j).
- Persist SHALL опираться **только** на результаты classify (Steps 4, 6) и algorithmic target sets — **не** на exact-dedup resolve Phase 1.
- **Carry-over in-memory** (не re-read из Neo4j между chunks):
  - `prev_chunk_entities` ← target entity set Step 4 → input Step 3 следующего chunk;
  - `prev_chunk_facts` ← target fact set Step 6 → input Step 5 следующего chunk;
  - `index=0` — оба пусты.

### Single transaction per chunk (§6.6.2)

- Все graph writes chunk'а — **одна** Neo4j write-транзакция: Document (только `index=0`), Chunk, `HAS_CHUNK`, `NEXT_CHUNK` (если есть prev), entities, facts, `MENTIONS`, commit.
- **Порядок внутри txn:** entities → facts → `MENTIONS`.
- Hard failure persist → rollback txn; при multi-chunk — compensating `delete_document` по §9.1.1 (наследие Step 2).

### Entity persist (из Step 4 classify)

**Два независимых случая** (аналог facts — carry-through vs classify batch):

| Источник в target set | Упоминание в chunk B | Entity node write | `MENTIONS` |
|-----------------------|----------------------|-------------------|------------|
| **Classify batch** (item из Step 3 changes) | Да — extract вернул change | по `action` ниже | **да** |
| **Carry-through** (из `prev_chunk_entities`, **не** в Step 3 output) | Нет | **нет** | **нет** |

| `action` (classify batch) | Graph write |
|-----------------------------|-------------|
| `insert` | CREATE Entity (classified `name`, `summary`, `entity_type`) |
| `update` | PATCH matched entity (`canonical_name`, `summary`, `entity_type`, aliases при rename) |
| `unchanged` | **без** entity write |

- Summary — **только** classified summary из Step 4; concat без LLM consolidation **запрещён**.

### Fact persist (из Step 6 classify)

**Два независимых случая** (см. Step 6 — carry-through vs classify `unchanged`):

| Источник в target set | Упоминание в chunk B | Persist write |
|-----------------------|----------------------|---------------|
| **Classify batch** (item из Step 5 changes) | Да — extract вернул change | по `action` ниже |
| **Carry-through** (из `prev_chunk_facts`, **не** в Step 5 output) | Нет | **нет** — `source_chunk_uuids` не меняется |

Graph writes **только** для items classify batch (Step 5 changes → Step 6 results). Carry-through facts участвуют в target set и carry-over следующего chunk, но **не** получают provenance union на этом chunk.

| `action` (classify batch) | Graph write |
|---------------------------|-------------|
| `insert` | CREATE `RELATES_TO` с `source_chunk_uuids: [current_chunk_uuid]` |
| `update` | PATCH matched fact (`fact`, `predicate`); re-embed при изменении текста |
| `unchanged` | Union `current_chunk_uuid` в `source_chunk_uuids` matched fact (I5) |

- Endpoints — `source_uuid` / `target_uuid` из target entity set; unary facts — self-loop (I3).
- `valid_at` / `invalid_at` — null (Step 11).

### Embeddings (§6.7)

- **Один batch** `embed()` на chunk для всех texts, требующих embedding: new/changed `canonical_name`, new/changed `fact`.
- Chunk **не** embed'ится.

### MENTIONS (§4.2)

- `(Chunk)-[:MENTIONS]->(Entity)` **только** для entities, **упомянутых в Step 3 extract** текущего chunk — т.е. uuids из **Step 4 classify batch** (`classified`), все `action` (insert, update, unchanged).
- Carry-through entities (в target set, но **не** в Step 3 output) — **без** `MENTIONS` на этом chunk (§4.2: «упомянул при extraction»).
- Entity как endpoint fact без entity extract на chunk — **без** `MENTIONS`; связь chunk ↔ fact — через `source_chunk_uuids` на `RELATES_TO`.

### IngestReport

- SHALL заполнять `entities_created`, `entities_merged`, `facts_created`, `facts_merged` по фактическим graph writes chunk'а.
- Validation rejections Steps 3–6 → `warnings`; отдельный per-chunk `facts_rejected` counter — только если pipeline явно считает rejected facts (иначе 0).

### Tenant scope

- Все writes scoped by `tenant_id` (I8); ingest lock на всём `add_document` (I9).

**MUST NOT** (запрещено)

- LLM-вызовы на persist path.
- Document-level dedup batch в памяти в конце ingest.
- Persist chunk'а до завершения Steps 3–6 для этого chunk.
- Union `source_chunk_uuids` для fact, **не** попавшего в Step 5 changes (carry-through).
- `MENTIONS` для entity carry-through или entity, **не** попавшей в Step 3 changes.

**INVARIANTS**

- I1: у каждого persisted `RELATES_TO` непустой `source_chunk_uuids`.
- I5: semantically same fact (`unchanged`) → provenance union, не duplicate edge.
- I7: extraction context — текст текущего chunk + in-memory carry-over; между chunks **не** re-read graph для carry-over.
- I8, I9: без изменений.

---

## Сценарии

### Happy path — single chunk
**Given** document с одним chunk, успешные Steps 3–6  
**When** persist  
**Then** Document + Chunk + entities + facts + `MENTIONS` в одной txn  
**And** `IngestReport` с ненулевыми counters при insert'ах  

---

### Multi-chunk — две txn, carry-over между ними
**Given** document с chunks `index=0`, `index=1`; для chunk 0 завершены Steps 3–6  
**When** persist chunk 0, затем Steps 3–6 и persist chunk 1  
**Then** chunk 0: Document + Chunk₀ + writes entities/facts/`MENTIONS` — **одна committed txn**  
**And** chunk 1: Chunk₁ + `NEXT_CHUNK` от Chunk₀ + writes entities/facts/`MENTIONS` — **отдельная committed txn**  
**And** Steps 3/5 chunk 1 получают carry-over из **in-memory** target sets chunk 0 (после его persist), без re-read графа  
**And** fact F с classify `unchanged` на chunk 1 получает union `source_chunk_uuids`; fact G только carry-through — **без** fact write  
**And** entity E только carry-through на chunk 1 — **без** `MENTIONS` на Chunk₁  

---

### Fact classify unchanged — упоминание в chunk B, provenance merge
**Given** fact F в графе с `source_chunk_uuids: [A]`; Step 5 chunk B вернул change для F; Step 6 — `action: unchanged`  
**When** persist chunk B  
**Then** `RELATES_TO` F содержит `[A, B]` без patch `fact`/`predicate`  
**And** `facts_merged` увеличен  

---

### Fact carry-through — нет упоминания в chunk B, provenance не трогаем
**Given** fact F в графе с `source_chunk_uuids: [A]`; F в `prev_chunk_facts`, но **отсутствует** в Step 5 output chunk B  
**When** persist chunk B  
**Then** F остаётся в in-memory target set (carry-over для chunk C)  
**And** `RELATES_TO` F по-прежнему `source_chunk_uuids: [A]` — **без** graph write для F  
**And** `facts_merged` не увеличен  

---

### Fact update
**Given** classify `action: update` с новым `fact` и `predicate`  
**When** persist  
**Then** matched `RELATES_TO` обновлён; `fact_embedding` пересчитан  

---

### Entity classify unchanged — упоминание в chunk B, MENTIONS only
**Given** entity E в графе; Step 3 chunk B вернул change для E; Step 4 — `action: unchanged`  
**When** persist chunk B  
**Then** Entity node не меняется  
**And** `(Chunk_B)-[:MENTIONS]->(E)` создан  

---

### Entity carry-through — нет упоминания в chunk B, MENTIONS не создаём
**Given** entity E в графе с `(Chunk_A)-[:MENTIONS]->(E)`; E в `prev_chunk_entities`, но **отсутствует** в Step 3 output chunk B  
**When** persist chunk B  
**Then** E остаётся в in-memory target set (carry-over для chunk C)  
**And** `(Chunk_B)-[:MENTIONS]->(E)` **не** создан  
**And** `(Chunk_A)-[:MENTIONS]->(E)` без изменений  

---

### Persist failure — rollback
**Given** multi-chunk ingest, chunk 0 committed, chunk 1 txn fails  
**When** exception propagates  
**Then** compensating delete document (§9.1.1)  
**And** partial document не остаётся  

---

## Вне scope

- Step 8: alias index cache refresh on persist.
- Step 9: fact candidate retrieval hardening.
- Step 15: `valid_at` / `invalid_at`, temporal invalidation (deferred, eval-driven).
- Step 14: idempotency / `content_hash` skip.
- Step 15: predicate vocabulary cap.
- Step 18: citation / anti-hallucination gates.

## Открытые вопросы

Нет.
