import random
import time

import pytest

from agentmem.search.hybrid_rank import (
    CHANNEL_FULLTEXT,
    CHANNEL_VECTOR,
    HybridCandidate,
    _longest_query_substring_ratio,
    _matched_query_tokens,
    rank_hybrid_candidates,
)


def _brute_force_substring_ratio(query: str, text: str) -> float:
    q = query.strip().lower()
    t = text.lower()
    if not q or not t:
        return 0.0
    if q in t:
        return 1.0
    for length in range(len(q), 2, -1):
        for start in range(len(q) - length + 1):
            sub = q[start : start + length]
            if " " not in sub and length < 4:
                continue
            if sub in t:
                return length / len(q)
    return 0.0


@pytest.mark.parametrize(
    ("query", "text", "expected"),
    [
        ("", "text", 0.0),
        ("query", "", 0.0),
        ("Red Car", "a red car here", 1.0),
        ("abcdef", "xxabcdxx", 4 / 6),
        ("abcxyz", "abc", 0.0),
        ("a bcxyz", "a bq", 3 / 7),
    ],
)
def test_longest_query_substring_ratio(query, text, expected):
    assert _longest_query_substring_ratio(query, text) == expected


def test_longest_query_substring_ratio_matches_brute_force():
    rnd = random.Random(7)
    for _ in range(5000):
        query = "".join(rnd.choice("ab C") for _ in range(rnd.randint(0, 12)))
        text = "".join(rnd.choice("ab c") for _ in range(rnd.randint(0, 12)))
        assert _longest_query_substring_ratio(query, text) == _brute_force_substring_ratio(
            query, text
        ), (query, text)


def test_matched_query_tokens_exact_prefix_and_fuzzy():
    text_tokens = {"ai", "engineering", "data", "tarasenko"}
    query_tokens = {"ai", "engineer", "database", "tarasenco", "eng", "sales"}

    assert _matched_query_tokens(query_tokens, text_tokens) == {
        "ai",
        "engineer",
        "database",
        "tarasenco",
    }


def test_rank_whole_chunk_query_is_fast_and_finds_the_mentioned_entity():
    rnd = random.Random(3)
    words = ["".join(rnd.choices("abcdefghijklmnop", k=rnd.randint(3, 10))) for _ in range(1500)]
    words[700:700] = ["Neoncorte", "robotics", "company"]
    chunk = " ".join(words)
    assert len(chunk) > 8000

    candidates = {
        "target": HybridCandidate(
            "target",
            "Neoncorte robotics company",
            bm25_score=20.0,
            vector_score=0.8,
            channels={CHANNEL_FULLTEXT, CHANNEL_VECTOR},
        ),
    }
    for index in range(20):
        candidates[f"noise-{index}"] = HybridCandidate(
            f"noise-{index}",
            " ".join("".join(rnd.choices("qrstuvwxyz", k=8)) for _ in range(50)),
            vector_score=0.7,
            channels={CHANNEL_VECTOR},
        )

    started = time.process_time()
    ranked = rank_hybrid_candidates(chunk, candidates)
    elapsed = time.process_time() - started

    assert ranked[0][0] == "target"
    # The quadratic scan needed minutes for this input; the margin is for slow CI machines.
    assert elapsed < 5.0
