import pytest

from agentmem.config import LUCENE_MAX_QUERY_CLAUSES
from agentmem.search.lucene import (
    build_fulltext_query,
    escape_lucene_query,
)


def test_escape_lucene_query_escapes_slashes_and_operators():
    assert escape_lucene_query("chemical/physical processing") == (r"chemical\/physical processing")
    assert escape_lucene_query('foo "bar"') == r"foo \"bar\""


def test_escape_lucene_query_neutralizes_boolean_operators():
    assert escape_lucene_query("OR family AND NOT Portland, OR") == (
        "or family and not Portland, or"
    )
    assert escape_lucene_query("ORDER ANDES NOTE") == "ORDER ANDES NOTE"


def test_build_fulltext_query_keeps_short_query_unchanged():
    text = "Acme Corp. (acme) and/or Acme"
    assert build_fulltext_query(text, field_count=3) == escape_lucene_query(text)


@pytest.mark.parametrize("field_count", [1, 3])
def test_build_fulltext_query_caps_distinct_terms(field_count):
    text = " ".join(f"term{index}" for index in range(2000))
    terms = build_fulltext_query(text, field_count=field_count).split()
    assert len(terms) == LUCENE_MAX_QUERY_CLAUSES // field_count
    assert len(set(terms)) == len(terms)


def test_build_fulltext_query_collapses_repeated_terms():
    assert build_fulltext_query("alpha Beta " * 1000, field_count=3) == "alpha beta"


def test_build_fulltext_query_prefers_names_over_short_words():
    filler = " ".join(f"w{index}" for index in range(500))
    terms = build_fulltext_query(f"{filler} BASF bioprocessing", field_count=3).split()
    assert "basf" in terms
    assert "bioprocessing" in terms


def test_build_fulltext_query_counts_ideographs_as_terms():
    text = "".join(chr(0x4E00 + index) for index in range(500))
    terms = build_fulltext_query(text, field_count=3).split()
    assert len(terms) == LUCENE_MAX_QUERY_CLAUSES // 3
