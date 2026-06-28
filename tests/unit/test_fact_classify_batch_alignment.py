from agentmem.models.extraction import (
    FactClassifyLLMItem,
    FactExtractChange,
)
from agentmem.pipeline.classify_facts import _align_classify_response


def test_align_fact_classify_response_no_warnings_when_counts_match():
    changes = [
        FactExtractChange(
            fact="Alice works at Acme Corp.",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    items = [
        FactClassifyLLMItem(
            action="insert",
            id=None,
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert aligned == items
    assert not warnings


def test_align_fact_classify_response_truncates_surplus():
    changes = [
        FactExtractChange(
            fact="Alice works at Acme Corp.",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    items = [
        FactClassifyLLMItem(
            action="insert",
            id=None,
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
        ),
        FactClassifyLLMItem(
            action="insert",
            id=None,
            fact="Bob works at Acme Corp.",
            predicate="WORKS_AT",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert len(aligned) == 1
    assert any("size mismatch" in warning for warning in warnings)
    assert any("surplus" in warning for warning in warnings)


def test_align_fact_classify_response_warns_on_missing_items():
    changes = [
        FactExtractChange(
            fact="Alice works at Acme Corp.",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
        FactExtractChange(
            fact="Bob works at Acme Corp.",
            source_uuid="b0bb0000-0000-4000-8000-000000000001",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    items = [
        FactClassifyLLMItem(
            action="insert",
            id=None,
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert len(aligned) == 1
    assert any("missing item for change" in warning for warning in warnings)
