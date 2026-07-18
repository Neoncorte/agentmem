from agentmem.models.extraction import ClassifiedEntityChange
from agentmem.pipeline.classify_entities import _merge_classified_for_persist


def test_extract_update_wins_over_classify_update_for_same_uuid():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    extract_update = ClassifiedEntityChange(
        action="update",
        uuid=entity_uuid,
        name="Acme Corp",
        qualifier="From extract.",
        entity_type="company",
    )
    classify_update = ClassifiedEntityChange(
        action="update",
        uuid=entity_uuid,
        name="Acme Corp",
        qualifier="From classify.",
        entity_type="company",
    )
    merged = _merge_classified_for_persist(
        [extract_update],
        [classify_update],
    )
    assert merged == [extract_update]


def test_classify_insert_kept_when_no_extract_collision():
    insert_uuid = "00000002-0000-4000-8000-000000000002"
    classify_insert = ClassifiedEntityChange(
        action="insert",
        uuid=insert_uuid,
        name="New Entity",
        qualifier="New qualifier.",
        entity_type="organization",
    )
    merged = _merge_classified_for_persist([], [classify_insert])
    assert merged == [classify_insert]
