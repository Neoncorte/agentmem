import pytest
from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import (
    EntityCreate,
    EntityUpdate,
)
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import (
    FactCreate,
    FactUpdate,
)
from pydantic import ValidationError


@pytest.mark.integration
async def test_entity_crud_scoped_by_tenant(knowledge_base, tenant_id):
    created = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice", summary="A person", aliases=["Al"]),
    )
    fetched = await knowledge_base.get_entity(tenant_id, created.uuid)
    assert fetched.canonical_name == "Alice"
    assert fetched.aliases == ["Al"]

    updated = await knowledge_base.update_entity(
        tenant_id,
        created.uuid,
        EntityUpdate(summary="Updated summary"),
    )
    assert updated.summary == "Updated summary"

    await knowledge_base.delete_entity(tenant_id, created.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_entity(tenant_id, created.uuid)


@pytest.mark.integration
async def test_same_canonical_name_in_different_tenants_is_isolated(knowledge_base):
    entity_a = await knowledge_base.create_entity(
        "tenant-a",
        EntityCreate(canonical_name="Shared Name"),
    )
    entity_b = await knowledge_base.create_entity(
        "tenant-b",
        EntityCreate(canonical_name="Shared Name"),
    )
    assert entity_a.uuid != entity_b.uuid
    assert entity_a.tenant_id == "tenant-a"
    assert entity_b.tenant_id == "tenant-b"


@pytest.mark.integration
async def test_create_fact_with_provenance(knowledge_base, tenant_id):
    doc = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-fact-provenance"),
    )
    chunk = await knowledge_base.create_chunk(
        tenant_id,
        ChunkCreate(document_uuid=doc.uuid, index=0, chunk_total=1, content="Alice knows Bob."),
    )
    source = await knowledge_base.create_entity(tenant_id, EntityCreate(canonical_name="Alice"))
    target = await knowledge_base.create_entity(tenant_id, EntityCreate(canonical_name="Bob"))

    fact = await knowledge_base.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="knows",
            fact="Alice knows Bob",
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    fetched = await knowledge_base.get_fact(tenant_id, fact.uuid)
    assert fetched.predicate == "knows"
    assert fetched.source_chunk_uuids == [chunk.uuid]
    assert fetched.tenant_id == tenant_id

    updated = await knowledge_base.update_fact(
        tenant_id,
        fact.uuid,
        FactUpdate(fact="Alice knows Bob well"),
    )
    assert updated.fact == "Alice knows Bob well"

    await knowledge_base.delete_fact(tenant_id, fact.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_fact(tenant_id, fact.uuid)


@pytest.mark.integration
async def test_create_unary_fact_self_loop(knowledge_base, tenant_id):
    doc = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-unary-fact"),
    )
    chunk = await knowledge_base.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=1,
            content="CompanyX was founded in 2020.",
        ),
    )
    company = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="CompanyX", entity_type="Organization"),
    )

    fact = await knowledge_base.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=company.uuid,
            target_entity_uuid=company.uuid,
            predicate="FOUNDED_IN",
            fact="CompanyX was founded in 2020",
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    fetched = await knowledge_base.get_fact(tenant_id, fact.uuid)
    assert fetched.source_entity_uuid == company.uuid
    assert fetched.target_entity_uuid == company.uuid
    assert fetched.predicate == "FOUNDED_IN"
    assert fetched.source_chunk_uuids == [chunk.uuid]


@pytest.mark.integration
async def test_create_fact_rejects_empty_provenance(knowledge_base, tenant_id):
    source = await knowledge_base.create_entity(tenant_id, EntityCreate(canonical_name="Alice"))
    target = await knowledge_base.create_entity(tenant_id, EntityCreate(canonical_name="Bob"))

    with pytest.raises(ValidationError, match="source_chunk_uuids"):
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="knows",
            fact="Alice knows Bob",
            source_chunk_uuids=[],
        )
