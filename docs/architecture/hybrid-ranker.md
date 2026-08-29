# Hybrid fact/entity ranker

> Score-aware fusion for **facts** and **entities**. Chunk search and cross-scope chunk fusion use fuzzy scores + RRF and are documented in [search.md](search.md).

## Summary

Canonical code: `src/agentmem/search/hybrid_rank.py` (`rank_hybrid_candidates`). Wired from `search_facts_hybrid` / `search_entities_hybrid`. There is **no LLM or cross-encoder** on the read path. Constants below match `src/agentmem/config.py`.

## Design decisions

Symmetric RRF only sees ranks. That loses:

- Absolute embedding strength (a weak cosine at rank 1 looks like a strong one).
- Absolute lexical evidence (exact / near-exact query match in the fact text).
- Agreement between channels beyond “appeared in both lists.”

The hybrid score is deliberately **score-aware**: BM25 and vector are normalized onto a stable absolute scale, then combined with language-agnostic lexical features. RRF remains only as a small auxiliary term when channel scores flatten.

---

## How it works

```
FTS (Lucene BM25, top-N)
  + Vector (cosine, top-N)
       │
       ▼
Union candidates
       │
       ▼
Drop vector-only hits below MIN_VECTOR_SCORE (FTS hits always kept)
       │
       ▼
Score each hit (channel norms + lexical signals + auxiliary RRF + boosts)
       │
       ▼
Post-fusion cutoff (relative + absolute floor + lexical rescue)
       │
       ▼
Cap to `limit`
```

Channel fetch size equals the caller `limit` (default search limit 20). Ranking, cutoff, and cap happen inside the hybrid ranker; the search service does **not** apply a second RRF-style cutoff to fact/entity lists.

`matched_via` on hits is `["fulltext"]`, `["vector"]`, or both.

### Channel normalization

**BM25 — lexical-anchored**

```
bm25_norm = lex(top1_fts) × (bm25 / bm25_top1)
```

`lex(top1_fts)` is a lexical absolute score of the top BM25 hit (exact match → 1.0; otherwise a blend of pool-IDF coverage, longest query substring, and anchor-token coverage).

Raw Lucene BM25 is not comparable across queries. Min–max over the pool loses absolute strength (a mediocre top-1 still maps to 1.0). Anchoring the top FTS hit’s BM25 to how well that text actually matches the query, then scaling other BM25 hits relative to top-1, keeps both absolute and relative information. Hits with no BM25 score get `bm25_norm = 0`.

**Vector — absolute floor anchor**

```
vector_norm = (score − MIN_VECTOR_SCORE) / (top1_vector − MIN_VECTOR_SCORE)
            for score ≥ MIN_VECTOR_SCORE, else 0
```

Default `MIN_VECTOR_SCORE = 0.7`. Cosine similarity already has a meaningful floor. Anchoring at 0.7 (instead of pool min) preserves that absolute scale and avoids promoting near-floor neighbors when the pool is tight.

Vector-only candidates below the floor are dropped before scoring. Dual-channel hits keep their FTS evidence even if vector is weak or missing from the gated vector rank list.

### Lexical signals

Computed over the candidate **text** (fact string, or entity name/aliases/qualifier/summary) and the query. Tokenization is Unicode word characters, length ≥ 2. Token matching allows exact match, RapidFuzz `ratio ≥ 85` (tokens length ≥ 4), and prefix overlap (min length ≥ 4).

| Signal | Definition | Role |
|--------|------------|------|
| **Exact** | Full query substring in text, or RapidFuzz `token_set_ratio ≥ 98` | Strong keyword / near-duplicate promotion |
| **Phrase** | Longest query substring ratio (exact character substrings) | Partial phrase overlap |
| **IDF coverage** | Pool-IDF-weighted fraction of query tokens matched in text | Prefer rare query terms that hit |
| **Anchor coverage** | Fraction of above-median-IDF query tokens matched | Penalize hits that miss the “important” query terms |

Pool IDF is computed **over the current candidate pool only** (not the whole graph):

```
idf(t) = log((N + 1) / (df(t) + 1)) + 1
```

Language-agnostic, no corpus stats store, and rare terms in *this* result set get more weight.

RapidFuzz may contribute to fusion (near-exact, vector-only soft gate). Cutoff **rescue** uses only `max(exact, idf_coverage, phrase)` with *exact* substring phrase—no RapidFuzz—so fuzzy near-matches cannot inflate the rescue threshold and keep noise in the list.

### Fusion score

Base channel weights (then optionally adjusted):

| Term | Default weight | Notes |
|------|----------------|-------|
| `vector_norm` | 0.35 | |
| `bm25_norm` | 0.25 | |
| RRF (both channels, `k=60`, scaled by `2/(k+1)`) | 0.12 | Auxiliary when scores flatten |
| Exact | 0.12 | |
| IDF coverage | 0.18 | |
| Phrase | 0.10 | |

Plus:

- **Dual-channel boost** (`+0.06`) when the hit is in FTS and in the gated vector rank list — rewards FTS∩vector agreement.
- **FTS-only boost** when BM25-strong (`bm25_norm > 0.4`) and anchor coverage ≥ 0.85 — keeps precise lexical hits that embeddings missed.
- **Vector-only soft gate:** dampen `vector_norm` using `max(phrase, idf, partial_ratio)` vs threshold `0.52`. Semantic neighbors with little lexical overlap are pushed down without hard-dropping them.
- **Incomplete anchors:** if query has ≥ 2 tokens and anchor coverage < 1, multiply the whole score by `0.55 + 0.45 × anchor_cov`.

**Dynamic channel weights (QPP).** When enabled (default), vector vs BM25 base weights are shifted by the coefficient of variation of each channel’s scores in the pool, then renormalized to keep `w_v + w_b` constant. Queries where one channel is more discriminative get a modest tilt toward that channel.

**Short queries (≤ 2 tokens).** Lexical terms are up-weighted and vector slightly down-weighted (`w_v × 0.78`, `w_b × 1.12`, exact/idf/phrase × ~1.1–1.35). Short entity-name queries are dominated by exact/FTS evidence; broad vector neighbors are usually noise.

### Post-fusion cutoff

After scoring, hits are sorted by fusion score. A hit is **kept** unless both of the following fail:

1. `score ≥ top1 × HYBRID_RELATIVE_CUTOFF` (default **0.58**), and
2. `score ≥ HYBRID_ABSOLUTE_FLOOR` (default **0.10**),

**or** its lexical rescue `max(exact, idf, phrase) ≥ HYBRID_LEXICAL_RESCUE_THRESHOLD` (default **0.45**).

Then the list is capped to `limit`.

- Relative cutoff removes the long tail under a strong top hit.
- Absolute floor removes universally weak scores when the whole pool is mediocre.
- Lexical rescue keeps strongly anchored hits (e.g. exact company name) that fuse below the relative line because vector/RRF terms are small.

Fusion scores live roughly in `[0, 1+]`. Do **not** reuse chunk/RRF cutoffs (`RELATIVE_CUTOFF=0.4`, `MIN_RRF_SCORE=0.01`) on this score band—they were calibrated for tiny RRF magnitudes.

## Invariants and constraints

1. Ranking, cutoff, and cap for facts/entities happen inside the hybrid ranker; `src/agentmem/search/service.py` does not re-apply an RRF-style cutoff to those lists.
2. Chunk search and cross-scope chunk fusion use a separate RRF path (`src/agentmem/search/merge.py`) with `RELATIVE_CUTOFF` / `MIN_RRF_SCORE`.
3. No LLM or cross-encoder on the read path.

## Configuration

Library defaults in `src/agentmem/config.py`:

| Constant | Default | Role |
|----------|--------:|------|
| `MIN_VECTOR_SCORE` | 0.7 | Vector floor + vector_norm anchor |
| `RRF_K` | 60 | Auxiliary RRF in fusion (also chunk RRF) |
| `HYBRID_RELATIVE_CUTOFF` | 0.58 | Relative post-fusion cutoff |
| `HYBRID_ABSOLUTE_FLOOR` | 0.10 | Absolute post-fusion floor |
| `HYBRID_LEXICAL_RESCUE_THRESHOLD` | 0.45 | Lexical rescue into the kept set |

Fusion term weights live on `HybridRankConfig` in `src/agentmem/search/hybrid_rank.py` (not exported as separate public knobs). See also [configuration](configuration.md).

## Related

| Path | Role |
|------|------|
| `src/agentmem/search/hybrid_rank.py` | Fusion, cutoff, candidate union |
| `src/agentmem/search/facts.py` | Fact FTS + vector → hybrid rank → hydrate |
| `src/agentmem/search/entities.py` | Entity FTS + vector → hybrid rank |
| `src/agentmem/search/fuzzy.py` | Token match / RapidFuzz helpers used by the ranker |
| `src/agentmem/search/merge.py` | RRF utilities for chunks / cross-scope |
| `src/agentmem/config.py` | Public numeric defaults |
| [search.md](search.md) | Full read path |
| `tests/integration/test_search_hybrid.py` | Behavioral proof |
