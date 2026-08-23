import pytest

from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import SourceType
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import FactCreate

MISSING_UUID = "00000000-0000-4000-8000-000000000099"


async def _seed_document_and_chunk(graph_store, tenant_id, *, title, content_hash, content):
    document = await graph_store.create_document(
        tenant_id,
        DocumentCreate(title=title, content_hash=content_hash, chunk_count=1),
    )
    chunk = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=document.uuid,
            index=0,
            chunk_total=1,
            content=content,
        ),
    )
    return document, chunk


@pytest.mark.integration
async def test_get_entity_returns_summary_and_top_facts(graph_store, knowledge_base, tenant_id):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(
            title="Entity read test",
            content_hash="hash-read-entity",
            chunk_count=1,
        ),
    )
    chunk = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=1,
            content="Alice works at Acme Corp.",
        ),
    )
    alice = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Alice",
            summary="An engineer",
            entity_type="Person",
        ),
    )
    acme = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Acme Corp",
            summary="A technology company",
            entity_type="Organization",
        ),
    )
    await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=alice.uuid,
            target_entity_uuid=acme.uuid,
            predicate="WORKS_AT",
            fact="Alice works at Acme Corp",
            source_chunk_uuids=[chunk.uuid],
        ),
    )

    detail = await knowledge_base.get_entity(tenant_id, alice.uuid, facts_limit=5)
    assert detail.uuid == alice.uuid
    assert detail.canonical_name == "Alice"
    assert detail.summary == "An engineer"
    assert detail.entity_type == "Person"
    assert not hasattr(detail, "name_embedding")
    assert len(detail.facts) == 1
    assert detail.facts[0].predicate == "WORKS_AT"
    assert detail.facts[0].target_entity.canonical_name == "Acme Corp"


@pytest.mark.integration
async def test_get_fact_returns_endpoints_and_source_citations(graph_store, knowledge_base, tenant_id):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(
            title="Fact read test",
            content_hash="hash-read-fact",
            source_type=SourceType.FILE,
            chunk_count=1,
        ),
    )
    chunk = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=1,
            content="Alice works at Acme Corp.",
        ),
    )
    alice = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice", summary="An engineer"),
    )
    acme = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Acme Corp", summary="A technology company"),
    )
    fact = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=alice.uuid,
            target_entity_uuid=acme.uuid,
            predicate="WORKS_AT",
            fact="Alice works at Acme Corp",
            source_chunk_uuids=[chunk.uuid],
        ),
    )

    detail = await knowledge_base.get_fact(tenant_id, fact.uuid)
    assert detail.fact_uuid == fact.uuid
    assert detail.fact == "Alice works at Acme Corp"
    assert detail.source_entity.canonical_name == "Alice"
    assert detail.target_entity.canonical_name == "Acme Corp"
    assert len(detail.source_citations) == 1
    assert detail.source_citations[0].chunk_uuid == chunk.uuid
    assert detail.source_citations[0].document_title == "Fact read test"


@pytest.mark.integration
async def test_get_chunk_returns_content_and_citation(graph_store, knowledge_base, tenant_id):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(
            title="Chunk read test",
            content_hash="hash-read-chunk",
            chunk_count=1,
        ),
    )
    chunk = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=1,
            content="Chunk body text.",
        ),
    )

    detail = await knowledge_base.get_chunk(tenant_id, chunk.uuid)
    assert detail.chunk_uuid == chunk.uuid
    assert detail.content == "Chunk body text."
    assert detail.document.document_uuid == doc.uuid
    assert detail.document.document_title == "Chunk read test"
    assert detail.label == "Chunk read test"


@pytest.mark.integration
async def test_get_document_returns_ordered_content(graph_store, knowledge_base, tenant_id):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(
            title="Multi section",
            content_hash="hash-read-document",
            chunk_count=2,
        ),
    )
    await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=2,
            content="Section A",
        ),
    )
    await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=1,
            chunk_total=2,
            content="Section B",
        ),
    )

    fetched = await knowledge_base.get_document(tenant_id, doc.uuid)
    assert fetched.uuid == doc.uuid
    assert fetched.title == "Multi section"
    assert fetched.chunk_count == 2
    assert fetched.content == "Section A\n\nSection B"


@pytest.mark.integration
@pytest.mark.parametrize(
    "method_name",
    ["get_entity", "get_fact", "get_chunk", "get_document"],
)
async def test_read_getters_not_found(knowledge_base, tenant_id, method_name):
    method = getattr(knowledge_base, method_name)
    with pytest.raises(NotFoundError):
        await method(tenant_id, MISSING_UUID)


@pytest.mark.integration
async def test_get_entity_returns_incoming_and_outgoing_facts(
        graph_store,
        knowledge_base,
        tenant_id,
):
    _, chunk = await _seed_document_and_chunk(
        graph_store,
        tenant_id,
        title="Neighborhood read test",
        content_hash="hash-read-neighborhood",
        content="Alice works at Acme and reports to Bob.",
    )
    alice = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice"),
    )
    acme = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Acme"),
    )
    bob = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Bob"),
    )
    carol = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Carol"),
    )
    dave = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Dave"),
    )
    outgoing = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=alice.uuid,
            target_entity_uuid=acme.uuid,
            predicate="WORKS_AT",
            fact="Alice works at Acme",
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    incoming = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=bob.uuid,
            target_entity_uuid=alice.uuid,
            predicate="MANAGES",
            fact="Bob manages Alice",
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=carol.uuid,
            target_entity_uuid=dave.uuid,
            predicate="KNOWS",
            fact="Carol knows Dave",
            source_chunk_uuids=[chunk.uuid],
        ),
    )

    detail = await knowledge_base.get_entity(tenant_id, alice.uuid)
    fact_uuids = {item.fact_uuid for item in detail.facts}
    predicates = {item.predicate for item in detail.facts}
    assert fact_uuids == {outgoing.uuid, incoming.uuid}
    assert predicates == {"WORKS_AT", "MANAGES"}


@pytest.mark.integration
async def test_get_entity_truncates_facts_by_created_at_desc(
        graph_store,
        knowledge_base,
        tenant_id,
):
    _, chunk = await _seed_document_and_chunk(
        graph_store,
        tenant_id,
        title="Facts limit read test",
        content_hash="hash-read-facts-limit",
        content="Alice has several roles.",
    )
    alice = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice"),
    )
    created_facts = []
    for index, predicate in enumerate(("ROLE_A", "ROLE_B", "ROLE_C"), start=1):
        target = await graph_store.create_entity(
            tenant_id,
            EntityCreate(canonical_name=f"Org {index}"),
        )
        created_facts.append(
            await graph_store.create_fact(
                tenant_id,
                FactCreate(
                    source_entity_uuid=alice.uuid,
                    target_entity_uuid=target.uuid,
                    predicate=predicate,
                    fact=f"Alice has {predicate}",
                    source_chunk_uuids=[chunk.uuid],
                ),
            ),
        )

    newest = sorted(created_facts, key=lambda fact: fact.created_at, reverse=True)
    detail = await knowledge_base.get_entity(tenant_id, alice.uuid, facts_limit=2)
    assert [item.fact_uuid for item in detail.facts] == [fact.uuid for fact in newest[:2]]
