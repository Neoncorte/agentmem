from agentmem.graph.ingest_persist import (
    EntityWrite,
    FactWrite,
)
from agentmem.models.entity import Entity
from agentmem.models.extraction import (
    ClassifiedEntityChange,
    ClassifiedFactChange,
)
from agentmem.models.fact import Fact
from agentmem.pipeline.normalize import (
    compute_fact_hash,
    entity_embedding_text,
)
from agentmem.pipeline.persist_chunk import (
    build_entity_writes_for_classified,
    build_fact_writes_for_classified,
    collect_embedding_batch,
    mention_entity_uuids_from_classified,
)
from datetime import (
    UTC,
    datetime,
)

_NOW = datetime(2025, 6, 1, 12, 0, 0, tzinfo=UTC)


def _entity(
        uuid: str,
        name: str,
        *,
        qualifier: str = "Qualifier.",
        summary: str = "Summary.",
        entity_type: str | None = None,
        aliases: list[str] | None = None,
) -> Entity:
    return Entity(
        uuid=uuid,
        tenant_id="tenant-test",
        canonical_name=name,
        qualifier=qualifier,
        summary=summary,
        entity_type=entity_type,
        aliases=aliases or [],
        created_at=_NOW,
        updated_at=_NOW,
    )


def _fact(
        uuid: str,
        fact_text: str,
        *,
        source_uuid: str,
        target_uuid: str,
        predicate: str = "PREDICATE",
) -> Fact:
    return Fact(
        uuid=uuid,
        tenant_id="tenant-test",
        source_entity_uuid=source_uuid,
        target_entity_uuid=target_uuid,
        predicate=predicate,
        fact=fact_text,
        fact_hash=compute_fact_hash(fact_text),
        source_chunk_uuids=["chunk-a"],
        created_at=_NOW,
    )


def test_mention_entity_uuids_includes_all_classify_batch_actions():
    classified = [
        ClassifiedEntityChange(
            action="insert",
            uuid="00000001-0000-4000-8000-000000000001",
            name="New Entity",
            qualifier="New.",
        ),
        ClassifiedEntityChange(
            action="update",
            uuid="00000002-0000-4000-8000-000000000002",
            name="Updated Entity",
            qualifier="Updated.",
        ),
        ClassifiedEntityChange(
            action="unchanged",
            uuid="00000003-0000-4000-8000-000000000003",
            name="Same Entity",
            qualifier="Same.",
        ),
    ]

    assert mention_entity_uuids_from_classified(classified) == [
        "00000001-0000-4000-8000-000000000001",
        "00000002-0000-4000-8000-000000000002",
        "00000003-0000-4000-8000-000000000003",
    ]


def test_build_entity_writes_insert_update_unchanged_and_counters():
    entity_uuid = "00000002-0000-4000-8000-000000000002"
    existing = _entity(entity_uuid, "Acme Corp", aliases=["Old Acme"])

    classified = [
        ClassifiedEntityChange(
            action="insert",
            uuid="00000001-0000-4000-8000-000000000001",
            name="New Entity",
            qualifier="New qualifier.",
            entity_type="organization",
        ),
        ClassifiedEntityChange(
            action="update",
            uuid=entity_uuid,
            name="Acme Corporation",
            qualifier="Updated qualifier.",
            entity_type="company",
        ),
        ClassifiedEntityChange(
            action="unchanged",
            uuid="00000003-0000-4000-8000-000000000003",
            name="Same Entity",
            qualifier="Same qualifier.",
        ),
    ]

    writes, created, merged = build_entity_writes_for_classified(
        classified,
        existing_by_uuid={entity_uuid: existing},
    )

    assert created == 1
    assert merged == 1
    assert len(writes) == 2
    assert writes[0] == EntityWrite(
        action="create",
        entity_uuid="00000001-0000-4000-8000-000000000001",
        canonical_name="New Entity",
        qualifier="New qualifier.",
        summary="",
        entity_type="organization",
        aliases=[],
        name_embedding=None,
    )
    assert writes[1].action == "update"
    assert writes[1].canonical_name == "Acme Corporation"
    assert writes[1].qualifier == "Updated qualifier."
    assert writes[1].summary == existing.summary
    assert writes[1].aliases == ["Acme Corp"]


def test_build_fact_writes_insert_update_unchanged_and_counters():
    fact_uuid = "00000002-0000-4000-8000-000000000002"
    source_uuid = "00000003-0000-4000-8000-000000000003"
    target_uuid = "00000004-0000-4000-8000-000000000004"
    existing = _fact(
        fact_uuid,
        "Old fact text.",
        source_uuid=source_uuid,
        target_uuid=target_uuid,
        predicate="OLD_PRED",
    )

    classified = [
        ClassifiedFactChange(
            action="insert",
            uuid="00000001-0000-4000-8000-000000000001",
            fact="Brand new fact.",
            predicate="NEW_PRED",
            source_uuid=source_uuid,
            target_uuid=target_uuid,
        ),
        ClassifiedFactChange(
            action="update",
            uuid=fact_uuid,
            fact="Updated fact text.",
            predicate="UPDATED_PRED",
            source_uuid=source_uuid,
            target_uuid=target_uuid,
        ),
        ClassifiedFactChange(
            action="unchanged",
            uuid="00000005-0000-4000-8000-000000000005",
            fact="Same fact text.",
            predicate="SAME_PRED",
            source_uuid=source_uuid,
            target_uuid=source_uuid,
        ),
    ]

    writes, created, merged = build_fact_writes_for_classified(
        classified,
        existing_by_uuid={fact_uuid: existing},
    )

    assert created == 1
    assert merged == 2
    assert len(writes) == 3
    assert writes[0].action == "create"
    assert writes[0].fact_hash == compute_fact_hash("Brand new fact.")
    assert writes[1].action == "update"
    assert writes[1].fact_hash == compute_fact_hash("Updated fact text.")
    assert writes[2].action == "merge"
    assert writes[2].fact_hash == ""


def test_carry_through_not_in_classified_produces_no_writes():
    classified_entities: list[ClassifiedEntityChange] = []
    classified_facts: list[ClassifiedFactChange] = []

    entity_writes, entities_created, entities_merged = build_entity_writes_for_classified(
        classified_entities,
        existing_by_uuid={},
    )
    fact_writes, facts_created, facts_merged = build_fact_writes_for_classified(
        classified_facts,
        existing_by_uuid={},
    )

    assert entity_writes == []
    assert fact_writes == []
    assert entities_created == 0
    assert entities_merged == 0
    assert facts_created == 0
    assert facts_merged == 0
    assert mention_entity_uuids_from_classified(classified_entities) == []


def test_collect_embedding_batch_unified_indexing():
    source_uuid = "00000003-0000-4000-8000-000000000003"
    target_uuid = "00000004-0000-4000-8000-000000000004"
    entity_uuid = "00000002-0000-4000-8000-000000000002"
    fact_uuid = "00000005-0000-4000-8000-000000000005"

    entity_writes = [
        EntityWrite(
            action="create",
            entity_uuid="00000001-0000-4000-8000-000000000001",
            canonical_name="New Entity",
            qualifier="Qualifier.",
            summary="Summary.",
            entity_type=None,
            aliases=[],
            name_embedding=None,
        ),
        EntityWrite(
            action="update",
            entity_uuid=entity_uuid,
            canonical_name="Renamed Entity",
            qualifier="Qualifier.",
            summary="Summary.",
            entity_type=None,
            aliases=[],
            name_embedding=None,
        ),
        EntityWrite(
            action="update",
            entity_uuid="00000006-0000-4000-8000-000000000006",
            canonical_name="Same Name",
            qualifier="Qualifier.",
            summary="Summary.",
            entity_type=None,
            aliases=[],
            name_embedding=None,
        ),
        EntityWrite(
            action="update",
            entity_uuid="00000009-0000-4000-8000-000000000009",
            canonical_name="Same Name",
            qualifier="Updated qualifier.",
            summary="Summary.",
            entity_type=None,
            aliases=[],
            name_embedding=None,
        ),
    ]
    fact_writes = [
        FactWrite(
            action="create",
            fact_uuid="00000007-0000-4000-8000-000000000007",
            source_entity_uuid=source_uuid,
            target_entity_uuid=target_uuid,
            predicate="PRED",
            fact="New fact text.",
            fact_hash=compute_fact_hash("New fact text."),
            fact_embedding=None,
        ),
        FactWrite(
            action="update",
            fact_uuid=fact_uuid,
            source_entity_uuid=source_uuid,
            target_entity_uuid=target_uuid,
            predicate="PRED",
            fact="Updated fact text.",
            fact_hash=compute_fact_hash("Updated fact text."),
            fact_embedding=None,
        ),
        FactWrite(
            action="merge",
            fact_uuid="00000008-0000-4000-8000-000000000008",
            source_entity_uuid=source_uuid,
            target_entity_uuid=source_uuid,
            predicate="PRED",
            fact="Unchanged fact.",
            fact_hash="",
            fact_embedding=None,
        ),
    ]

    texts, indices = collect_embedding_batch(
        entity_writes,
        fact_writes,
        existing_entities={
            entity_uuid: _entity(entity_uuid, "Old Name"),
            "00000006-0000-4000-8000-000000000006": _entity(
                "00000006-0000-4000-8000-000000000006",
                "Same Name",
            ),
            "00000009-0000-4000-8000-000000000009": _entity(
                "00000009-0000-4000-8000-000000000009",
                "Same Name",
                qualifier="Old qualifier.",
            ),
        },
        existing_facts={
            fact_uuid: _fact(
                fact_uuid,
                "Old fact text.",
                source_uuid=source_uuid,
                target_uuid=target_uuid,
            ),
        },
    )

    assert texts == [
        entity_embedding_text("New Entity", "Qualifier."),
        entity_embedding_text("Renamed Entity", "Qualifier."),
        entity_embedding_text("Same Name", "Updated qualifier."),
        "New fact text.",
        "Updated fact text.",
    ]
    assert indices == [
        ("entity", 0, "name_embedding"),
        ("entity", 1, "name_embedding"),
        ("entity", 3, "name_embedding"),
        ("fact", 0, "fact_embedding"),
        ("fact", 1, "fact_embedding"),
    ]
