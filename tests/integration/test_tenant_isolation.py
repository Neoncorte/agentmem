import pytest

from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import FactCreate


@pytest.mark.integration
async def test_document_not_visible_across_tenants(graph_store):
    created = await graph_store.create_document(
        "tenant-a",
        DocumentCreate(content_hash="hash-cross-tenant-doc"),
    )

    with pytest.raises(NotFoundError):
        await graph_store.get_document("tenant-b", created.uuid)


@pytest.mark.integration
async def test_entity_not_visible_across_tenants(graph_store):
    created = await graph_store.create_entity(
        "tenant-a",
        EntityCreate(canonical_name="Hidden Entity"),
    )

    with pytest.raises(NotFoundError):
        await graph_store.get_entity("tenant-b", created.uuid)


@pytest.mark.integration
async def test_knowledge_base_read_getters_not_visible_across_tenants(
        graph_store,
        knowledge_base,
):
    document = await graph_store.create_document(
        "tenant-a",
        DocumentCreate(title="Hidden document", content_hash="hash-kb-cross-tenant"),
    )
    chunk = await graph_store.create_chunk(
        "tenant-a",
        ChunkCreate(
            document_uuid=document.uuid,
            index=0,
            chunk_total=1,
            content="Alice works at Acme.",
        ),
    )
    alice = await graph_store.create_entity(
        "tenant-a",
        EntityCreate(canonical_name="Alice"),
    )
    acme = await graph_store.create_entity(
        "tenant-a",
        EntityCreate(canonical_name="Acme"),
    )
    fact = await graph_store.create_fact(
        "tenant-a",
        FactCreate(
            source_entity_uuid=alice.uuid,
            target_entity_uuid=acme.uuid,
            predicate="WORKS_AT",
            fact="Alice works at Acme",
            source_chunk_uuids=[chunk.uuid],
        ),
    )

    with pytest.raises(NotFoundError):
        await knowledge_base.get_document("tenant-b", document.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_chunk("tenant-b", chunk.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_entity("tenant-b", alice.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_fact("tenant-b", fact.uuid)
