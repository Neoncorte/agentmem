from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityExtractChange,
)
from agentmem.pipeline.target_entity_set import resolve_extract_entities


def _hint(
        uuid: str,
        name: str = "Acme Corp",
        qualifier: str = "Qualifier.",
        summary: str = "Summary.",
) -> CarryOverEntity:
    return CarryOverEntity(uuid=uuid, name=name, qualifier=qualifier, summary=summary)


def test_unchanged_returns_hint_as_is():
    hint = _hint("00000001-0000-4000-8000-000000000001")
    resolved, persist_updates, warnings = resolve_extract_entities(
        [EntityExtractChange(action="unchanged", uuid=hint.uuid)],
        [hint],
    )
    assert resolved == [hint]
    assert persist_updates == []
    assert warnings == []


def test_update_merges_qualifier_and_preserves_summary_from_hint():
    hint = _hint(
        "00000001-0000-4000-8000-000000000001",
        qualifier="Old qualifier.",
        summary="Old summary.",
    )
    resolved, persist_updates, warnings = resolve_extract_entities(
        [
            EntityExtractChange(
                action="update",
                uuid=hint.uuid,
                qualifier="New qualifier.",
            ),
        ],
        [hint],
    )
    assert len(resolved) == 1
    assert resolved[0].qualifier == "New qualifier."
    assert resolved[0].summary == "Old summary."
    assert resolved[0].name == hint.name
    assert len(persist_updates) == 1
    assert persist_updates[0] == ClassifiedEntityChange(
        action="update",
        uuid=hint.uuid,
        name=hint.name,
        qualifier="New qualifier.",
        entity_type=hint.entity_type,
    )
    assert warnings == []


def test_missing_hint_uuid_emits_warning_and_skips():
    hint = _hint("00000001-0000-4000-8000-000000000001")
    missing_uuid = "00000002-0000-4000-8000-000000000002"
    resolved, persist_updates, warnings = resolve_extract_entities(
        [EntityExtractChange(action="unchanged", uuid=missing_uuid)],
        [hint],
    )
    assert resolved == []
    assert persist_updates == []
    assert len(warnings) == 1
    assert missing_uuid in warnings[0]
    assert "not found in hint" in warnings[0]


def test_update_name_only_preserves_qualifier_and_summary_from_hint():
    hint = _hint(
        "00000001-0000-4000-8000-000000000001",
        name="ACME",
        qualifier="Old qualifier.",
        summary="Old summary.",
    )
    resolved, persist_updates, warnings = resolve_extract_entities(
        [
            EntityExtractChange(
                action="update",
                uuid=hint.uuid,
                name="Acme Corporation",
            ),
        ],
        [hint],
    )
    assert warnings == []
    assert len(resolved) == 1
    assert resolved[0].name == "Acme Corporation"
    assert resolved[0].qualifier == "Old qualifier."
    assert resolved[0].summary == "Old summary."
    assert persist_updates[0].name == "Acme Corporation"
    assert persist_updates[0].qualifier == "Old qualifier."


def test_insert_changes_are_ignored():
    hint = _hint("00000001-0000-4000-8000-000000000001")
    resolved, persist_updates, warnings = resolve_extract_entities(
        [
            EntityExtractChange(
                action="insert",
                name="New Entity",
                qualifier="New qualifier.",
            ),
        ],
        [hint],
    )
    assert resolved == []
    assert persist_updates == []
    assert warnings == []
