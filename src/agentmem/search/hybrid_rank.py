"""Score-aware hybrid fusion for entity and fact search.

Combines lexical-anchored BM25, absolute vector anchor, auxiliary RRF,
pool-IDF lexical signals, QPP channel weights, and post-fusion cutoff
with lexical rescue.

BM25 norm: lex(top1_fts) * (bm25 / bm25_top1).
Vector norm: (score - min_vector) / (top1_vector - min_vector).
"""

from __future__ import annotations

import math
import re
from agentmem.config import (
    HYBRID_ABSOLUTE_FLOOR,
    HYBRID_LEXICAL_RESCUE_THRESHOLD,
    HYBRID_RELATIVE_CUTOFF,
    MIN_VECTOR_SCORE,
    RRF_K,
)
from agentmem.search.fuzzy import fuzzy_token_matches
from dataclasses import (
    dataclass,
    field,
)
from rapidfuzz import fuzz

CHANNEL_FULLTEXT = "fulltext"
CHANNEL_VECTOR = "vector"


@dataclass
class HybridCandidate:
    key: str
    text: str
    bm25_score: float | None = None
    vector_score: float | None = None
    channels: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class HybridRankConfig:
    """Tunable fusion parameters (defaults from research, not grid-retuned)."""

    min_vector_score: float = MIN_VECTOR_SCORE
    limit: int = 10
    rrf_k: int = RRF_K
    w_vector: float = 0.35
    w_bm25: float = 0.25
    w_rrf: float = 0.12
    w_idf_coverage: float = 0.18
    w_phrase_anchor: float = 0.10
    w_exact_query: float = 0.12
    dual_channel_boost: float = 0.06
    fts_only_boost: float = 0.12
    vector_only_lexical_gate: float = 0.52
    dynamic_channel_weight: bool = True
    relative_cutoff: float = HYBRID_RELATIVE_CUTOFF
    absolute_floor: float = HYBRID_ABSOLUTE_FLOOR
    lexical_rescue_threshold: float = HYBRID_LEXICAL_RESCUE_THRESHOLD


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"\w+", text.lower(), flags=re.UNICODE) if len(t) >= 2]


def _token_match(query_tok: str, text_tokens: set[str]) -> bool:
    if query_tok in text_tokens:
        return True
    if len(query_tok) < 4:
        return False
    for tt in text_tokens:
        if len(tt) < 4:
            continue
        if fuzzy_token_matches(query_tok, tt):
            return True
        if tt.startswith(query_tok) or query_tok.startswith(tt):
            if min(len(tt), len(query_tok)) >= 4:
                return True
    return False


def _longest_query_substring_ratio(query: str, text: str) -> float:
    q = query.strip().lower()
    t = text.lower()
    if not q or not t:
        return 0.0
    if q in t:
        return 1.0
    best = 0
    n = len(q)
    for length in range(n, 2, -1):
        for start in range(n - length + 1):
            sub = q[start: start + length]
            if " " not in sub and length < 4:
                continue
            if sub in t and length > best:
                best = length
        if best > 0:
            break
    return best / n if n else 0.0


def _phrase_score(query: str, text: str) -> float:
    return _longest_query_substring_ratio(query, text)


def _phrase_score_fuzzy(query: str, text: str) -> float:
    if not query.strip() or not text.strip():
        return 0.0
    return fuzz.partial_ratio(query, text) / 100.0


def _pool_idf_weights(query_tokens: list[str], texts: list[str]) -> dict[str, float]:
    if not query_tokens:
        return {}
    n = len(texts)
    token_sets = [set(tokenize(tx)) for tx in texts]
    weights: dict[str, float] = {}
    for tok in query_tokens:
        df = sum(1 for ts in token_sets if _token_match(tok, ts))
        weights[tok] = math.log((n + 1) / (df + 1)) + 1.0
    return weights


def _anchor_token_coverage(query_tokens: list[str], text: str, idf: dict[str, float]) -> float:
    if not query_tokens or not idf:
        return 1.0
    weights = list(idf.values())
    median_idf = sorted(weights)[len(weights) // 2]
    anchor_tokens = [t for t in query_tokens if idf.get(t, 0.0) >= median_idf]
    if not anchor_tokens:
        anchor_tokens = query_tokens
    text_tokens = set(tokenize(text))
    matched = sum(1 for t in anchor_tokens if _token_match(t, text_tokens))
    return matched / len(anchor_tokens)


def _idf_coverage(query_tokens: list[str], text: str, idf: dict[str, float]) -> float:
    if not query_tokens or not idf:
        return 0.0
    text_tokens = set(tokenize(text))
    num = sum(idf[t] for t in query_tokens if _token_match(t, text_tokens))
    den = sum(idf.values())
    return num / den if den > 0 else 0.0


def _lexical_absolute_score(
        query: str,
        text: str,
        q_tokens: list[str],
        idf: dict[str, float],
) -> float:
    ql = query.strip().lower()
    phrase = _phrase_score(query, text)
    exact = 1.0 if ql and ql in text.lower() else 0.0
    idf_cov = _idf_coverage(q_tokens, text, idf)
    anchor_cov = _anchor_token_coverage(q_tokens, text, idf)
    return min(1.0, 0.40 * idf_cov + 0.35 * phrase + 0.25 * anchor_cov) if exact < 1.0 else 1.0


def _lexical_rescue_score(
        query: str,
        text: str,
        q_tokens: list[str],
        idf: dict[str, float],
) -> float:
    """Cutoff rescue: max(exact, idf, phrase) — no RapidFuzz in rescue."""
    ql = query.strip().lower()
    exact = 1.0 if ql and ql in text.lower() else 0.0
    phrase = _phrase_score(query, text)
    idf_cov = _idf_coverage(q_tokens, text, idf)
    return max(exact, idf_cov, phrase)


def _fts_lexical_anchor(
        cands: dict[str, HybridCandidate],
        fts_scores: dict[str, float],
        *,
        query: str,
        q_tokens: list[str],
        idf: dict[str, float],
) -> tuple[float, float]:
    if not fts_scores:
        return 0.0, 0.0
    top_uid = max(fts_scores, key=lambda uid: fts_scores[uid])
    top_bm25 = fts_scores[top_uid]
    lex = _lexical_absolute_score(query, cands[top_uid].text, q_tokens, idf)
    return lex, top_bm25


def _lexical_anchored_bm25(
        bm25: float | None,
        *,
        lex_anchor: float,
        top_bm25: float,
) -> float:
    if bm25 is None or top_bm25 <= 0.0 or lex_anchor <= 0.0:
        return 0.0
    return lex_anchor * min(1.0, bm25 / top_bm25)


def _cv(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    if mean <= 1e-9:
        return 0.0
    var = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(var) / mean


def _rrf_contribution(rank: int, *, k: int) -> float:
    return 1.0 / (k + rank)


def _rank_by(scores: dict[str, float]) -> dict[str, int]:
    ordered = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    return {uid: i + 1 for i, (uid, _) in enumerate(ordered)}


def union_channel_candidates(
        *,
        fts: list[HybridCandidate],
        vector: list[HybridCandidate],
) -> dict[str, HybridCandidate]:
    out: dict[str, HybridCandidate] = {}
    for hit in fts:
        if hit.key not in out:
            out[hit.key] = HybridCandidate(hit.key, hit.text)
        out[hit.key].bm25_score = hit.bm25_score
        out[hit.key].channels.add(CHANNEL_FULLTEXT)
        if not out[hit.key].text:
            out[hit.key].text = hit.text
    for hit in vector:
        if hit.key not in out:
            out[hit.key] = HybridCandidate(hit.key, hit.text)
        out[hit.key].vector_score = hit.vector_score
        out[hit.key].channels.add(CHANNEL_VECTOR)
        if not out[hit.key].text:
            out[hit.key].text = hit.text
    return out


def _dynamic_channel_weights(
        cands: dict[str, HybridCandidate],
        *,
        min_vector: float,
        base_v: float,
        base_b: float,
) -> tuple[float, float]:
    vec_vals = [
        c.vector_score
        for c in cands.values()
        if c.vector_score is not None and c.vector_score >= min_vector
    ]
    bm_vals = [c.bm25_score for c in cands.values() if c.bm25_score is not None]
    cv_v = _cv(vec_vals)
    cv_b = _cv(bm_vals)
    total = cv_v + cv_b
    if total <= 1e-9:
        return base_v, base_b
    w_v = base_v + 0.25 * (cv_v / total)
    w_b = base_b + 0.25 * (cv_b / total)
    scale = base_v + base_b
    s = w_v + w_b
    return w_v / s * scale, w_b / s * scale


def _apply_cutoff(
        scored: list[tuple[str, float, float]],
        *,
        relative_cutoff: float,
        absolute_floor: float,
        lexical_rescue: float,
) -> list[tuple[str, float]]:
    if not scored:
        return []
    scored.sort(key=lambda x: (-x[1], x[0]))
    top = scored[0][1]
    rel_thr = top * relative_cutoff
    kept: list[tuple[str, float]] = []
    for uid, score, lex in scored:
        if score < absolute_floor and lex < lexical_rescue:
            continue
        if score < rel_thr and lex < lexical_rescue:
            continue
        kept.append((uid, score))
    return kept


def rank_hybrid_candidates(
        query: str,
        candidates: dict[str, HybridCandidate],
        config: HybridRankConfig | None = None,
) -> list[tuple[str, float, list[str]]]:
    """Rank candidates; return (key, fusion_score, matched_via) ordered DESC."""
    cfg = config or HybridRankConfig()

    filtered: dict[str, HybridCandidate] = {}
    for uid, c in candidates.items():
        v = c.vector_score
        if v is not None and v < cfg.min_vector_score and CHANNEL_FULLTEXT not in c.channels:
            continue
        filtered[uid] = c
    cands = filtered

    fts_scores = {
        uid: c.bm25_score or 0.0
        for uid, c in cands.items()
        if c.bm25_score is not None
    }
    vec_scores = {
        uid: c.vector_score or 0.0
        for uid, c in cands.items()
        if c.vector_score is not None and (c.vector_score or 0) >= cfg.min_vector_score
    }
    fts_ranks = _rank_by(fts_scores)
    vec_ranks = _rank_by(vec_scores)

    q_tokens = tokenize(query)
    ql = query.strip().lower()
    idf = _pool_idf_weights(q_tokens, [c.text for c in cands.values()])

    lex_top1, bm25_top1 = _fts_lexical_anchor(
        cands,
        fts_scores,
        query=query,
        q_tokens=q_tokens,
        idf=idf,
    )

    vec_vals = list(vec_scores.values())
    vec_anchor = cfg.min_vector_score
    vec_span = (max(vec_vals) - vec_anchor) if vec_vals else 1.0
    if vec_span <= 1e-9:
        vec_span = 1.0

    if cfg.dynamic_channel_weight:
        w_v, w_b = _dynamic_channel_weights(
            cands,
            min_vector=cfg.min_vector_score,
            base_v=cfg.w_vector,
            base_b=cfg.w_bm25,
        )
    else:
        w_v, w_b = cfg.w_vector, cfg.w_bm25

    short_query = len(q_tokens) <= 2
    if short_query:
        w_v *= 0.78
        w_b *= 1.12
        w_exact = cfg.w_exact_query * 1.35
        w_idf = cfg.w_idf_coverage * 1.1
        w_phrase = cfg.w_phrase_anchor * 1.1
    else:
        w_exact = cfg.w_exact_query
        w_idf = cfg.w_idf_coverage
        w_phrase = cfg.w_phrase_anchor

    rrf_max = 2.0 / (cfg.rrf_k + 1)
    scored_lex: list[tuple[str, float, float]] = []

    for uid, c in cands.items():
        phrase = _phrase_score(query, c.text)
        exact = 1.0 if ql and ql in c.text.lower() else 0.0
        if exact < 1.0 and fuzz.token_set_ratio(query, c.text) >= 98:
            exact = 1.0
        idf_cov = _idf_coverage(q_tokens, c.text, idf)
        anchor_cov = _anchor_token_coverage(q_tokens, c.text, idf)
        lex_rescue = _lexical_rescue_score(query, c.text, q_tokens, idf)

        v_raw = c.vector_score or 0.0
        v_norm = max(0.0, (v_raw - vec_anchor) / vec_span) if v_raw >= vec_anchor else 0.0
        b_norm = _lexical_anchored_bm25(
            c.bm25_score,
            lex_anchor=lex_top1,
            top_bm25=bm25_top1,
        )

        rrf = _rrf_contribution(fts_ranks[uid], k=cfg.rrf_k) if uid in fts_ranks else 0.0
        rrf += _rrf_contribution(vec_ranks[uid], k=cfg.rrf_k) if uid in vec_ranks else 0.0
        rrf_norm = rrf / rrf_max if rrf_max > 0 else 0.0

        dual = (
            cfg.dual_channel_boost
            if (CHANNEL_FULLTEXT in c.channels and uid in vec_ranks)
            else 0.0
        )

        fts_only = CHANNEL_FULLTEXT in c.channels and uid not in vec_ranks
        vector_only = uid in vec_ranks and CHANNEL_FULLTEXT not in c.channels

        if vector_only:
            lexical_gate = max(phrase, idf_cov, _phrase_score_fuzzy(query, c.text))
            if lexical_gate < cfg.vector_only_lexical_gate:
                v_norm *= lexical_gate / cfg.vector_only_lexical_gate
            else:
                v_norm *= 0.85 + 0.15 * min(1.0, lexical_gate)

        fts_boost = (
            cfg.fts_only_boost * b_norm * anchor_cov
            if fts_only and b_norm > 0.4 and anchor_cov >= 0.85
            else 0.0
        )

        score = (
                w_v * v_norm
                + w_b * b_norm
                + cfg.w_rrf * rrf_norm
                + w_exact * exact
                + w_idf * idf_cov
                + w_phrase * phrase
                + dual
                + fts_boost
        )
        if anchor_cov < 1.0 and len(q_tokens) >= 2:
            score *= 0.55 + 0.45 * anchor_cov
        scored_lex.append((uid, score, lex_rescue))

    kept = _apply_cutoff(
        scored_lex,
        relative_cutoff=cfg.relative_cutoff,
        absolute_floor=cfg.absolute_floor,
        lexical_rescue=cfg.lexical_rescue_threshold,
    )[: cfg.limit]

    return [
        (uid, score, sorted(cands[uid].channels))
        for uid, score in kept
    ]
