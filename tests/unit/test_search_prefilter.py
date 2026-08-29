from datetime import (
    UTC,
    datetime,
)

import pytest
from pydantic import ValidationError

from agentmem.graph.prefilter import (
    _build_document_predicates,
    filters_require_pre_filter,
    reference_time_predicate,
)
from agentmem.models.errors import AgentMemValidationError
from agentmem.models.search import (
    DateRange,
    SearchFilters,
)


def test_filters_require_pre_filter_detects_metadata():
    assert filters_require_pre_filter(SearchFilters(document_metadata={"session_id": "s1"}))
    assert not filters_require_pre_filter(None)
    assert not filters_require_pre_filter(SearchFilters())


def test_filters_require_pre_filter_detects_source_and_time_fields():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    assert filters_require_pre_filter(SearchFilters(source_type=["user_message"]))
    assert filters_require_pre_filter(SearchFilters(source_actor="alice"))
    assert filters_require_pre_filter(SearchFilters(document_uuids=["doc-1"]))
    assert filters_require_pre_filter(SearchFilters(chunk_uuids=["chunk-1"]))
    assert filters_require_pre_filter(SearchFilters(reference_time_range=DateRange(start=start)))


def test_build_document_predicates_supports_primitive_metadata():
    filters = SearchFilters(
        document_metadata={
            "session_id": "sess-42",
            "version": 2,
            "ratio": 1.5,
            "active": True,
        },
    )
    clauses, params, metadata_count = _build_document_predicates(filters)
    assert metadata_count == 4
    assert "d.metadata_session_id = $metadata_0" in clauses
    assert "d.metadata_version = $metadata_1" in clauses
    assert "d.metadata_ratio = $metadata_2" in clauses
    assert "d.metadata_active = $metadata_3" in clauses
    assert params["metadata_0"] == "sess-42"
    assert params["metadata_1"] == 2
    assert params["metadata_2"] == 1.5
    assert params["metadata_3"] is True


def test_reference_time_predicate_builds_inclusive_bounds():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 3, 31, tzinfo=UTC)
    clause, params = reference_time_predicate(DateRange(start=start, end=end))
    assert "d.reference_time >= $reference_time_start" in clause
    assert "d.reference_time <= $reference_time_end" in clause
    assert params["reference_time_start"] == start
    assert params["reference_time_end"] == end


def test_search_filters_rejects_nested_document_metadata():
    with pytest.raises(ValidationError):
        SearchFilters(document_metadata={"session_id": {"nested": True}})


def test_search_filters_rejects_invalid_metadata_keys():
    with pytest.raises(AgentMemValidationError, match="Invalid index_key"):
        SearchFilters(document_metadata={"bad-key": "value"})
