from dataclasses import dataclass

import pytest

from agentmem.search.fuzzy import (
    best_chunk_uuid_by_fuzzy,
    build_alignment_snippet,
    entity_text_for_fuzzy,
    fuzzy_token_set_score,
    gate_and_sort_fts_by_fuzzy,
)


def test_fuzzy_token_set_score_normalizes_to_unit_interval():
    score = fuzzy_token_set_score("hello world", "hello world")
    assert 0.0 <= score <= 1.0
    assert score == pytest.approx(1.0)


def test_fuzzy_token_set_score_empty_inputs_return_zero():
    assert fuzzy_token_set_score("", "text") == 0.0
    assert fuzzy_token_set_score("query", "") == 0.0


def test_entity_text_for_fuzzy_joins_non_empty_parts():
    text = entity_text_for_fuzzy(
        canonical_name="Acme",
        aliases=["ACME Corp", "Acme Inc"],
        qualifier="US",
        summary="A company",
    )
    assert text == "Acme ACME Corp Acme Inc US A company"


def test_entity_text_for_fuzzy_skips_empty_parts():
    assert (
        entity_text_for_fuzzy(
            canonical_name="Acme",
            aliases=["", "  "],
            qualifier="",
            summary="",
        )
        == "Acme"
    )


@dataclass
class _FtsHit:
    key: str
    text: str
    score: float = 0.0


def test_gate_and_sort_fts_by_fuzzy_filters_and_sorts():
    hits = [
        _FtsHit("low", "blue boat", score=9.0),
        _FtsHit("high", "red sports car", score=1.0),
    ]
    gated = gate_and_sort_fts_by_fuzzy(
        hits,
        query="red car",
        text_fn=lambda hit: hit.text,
        min_fuzzy_score=0.65,
        score_fn=lambda hit, fs: _FtsHit(hit.key, hit.text, fs),
    )
    assert [hit.key for hit in gated] == ["high"]
    assert gated[0].score >= 0.65


def test_build_alignment_snippet_returns_none_when_content_fits():
    assert build_alignment_snippet("short", "query", 400) is None


def test_build_alignment_snippet_adds_ellipsis_when_trimmed():
    content = "prefix " + ("x" * 200) + " TARGET " + ("y" * 200) + " suffix"
    snippet = build_alignment_snippet(content, "TARGET", 80)
    assert snippet is not None
    assert "TARGET" in snippet
    assert snippet.startswith("...")
    assert snippet.endswith("...")


def test_best_chunk_uuid_by_fuzzy_picks_highest_score():
    contents = {
        "a": "unrelated",
        "b": "red sports car with mileage",
    }
    assert best_chunk_uuid_by_fuzzy("red car", contents, fallback_order=["a", "b"]) == "b"


def test_best_chunk_uuid_by_fuzzy_tie_breaks_to_first_in_fallback_order():
    contents = {"a": "hello world", "b": "hello world"}
    assert best_chunk_uuid_by_fuzzy("hello", contents, fallback_order=["a", "b"]) == "a"


def test_best_chunk_uuid_by_fuzzy_rejects_empty_fallback():
    with pytest.raises(ValueError, match="fallback_order must not be empty"):
        best_chunk_uuid_by_fuzzy("q", {}, fallback_order=[])
