from agentmem.models.extraction import (
    EntityExtractChange,
    EntityClassifyLLMItem,
)
from agentmem.pipeline.classify_entities import _align_classify_response


def test_align_classify_response_no_warnings_when_counts_match():
    changes = [EntityExtractChange(action="insert", name="A", qualifier="s.")]
    items = [
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="A",
            qualifier="s.",
            entity_type="Thing",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert aligned == items
    assert not warnings


def test_align_classify_response_truncates_surplus():
    changes = [EntityExtractChange(action="insert", name="A", qualifier="s.")]
    items = [
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="A",
            qualifier="s.",
            entity_type="Thing",
        ),
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="B",
            qualifier="s.",
            entity_type="Thing",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert len(aligned) == 1
    assert any("size mismatch" in warning for warning in warnings)
    assert any("surplus" in warning for warning in warnings)


def test_align_classify_response_warns_on_missing_items():
    changes = [
        EntityExtractChange(action="insert", name="A", qualifier="s."),
        EntityExtractChange(action="insert", name="B", qualifier="s."),
    ]
    items = [
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="A",
            qualifier="s.",
            entity_type="Thing",
        ),
    ]
    aligned, warnings = _align_classify_response(items, changes)
    assert len(aligned) == 1
    assert any("missing item for change 'B'" in warning for warning in warnings)
