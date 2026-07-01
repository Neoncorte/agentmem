import pytest

from agentmem.graph.ingest_persist import (
    FactWrite,
    IngestPersistPlan,
    persist_ingest_plan,
)
from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.fact import FactCreate
from agentmem.pipeline.normalize import compute_fact_hash
from tests.helpers import REFERENCE_TIME


@pytest.mark.integration
async def test_persist_fact_update_unions_source_chunk_provenance(
        knowledge_base,
        tenant_id,
        neo4j_driver,
):
    doc1 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-provenance-doc1"),
    )
    chunk1 = await knowledge_base.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc1.uuid,
            index=0,
            chunk_total=1,
            content="Neoncorte provides AI screening.",
        ),
    )
    source = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Neoncorte"),
    )
    target = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="AI Screening"),
    )
    fact_text = "Neoncorte provides AI-enhanced screening services."
    existing = await knowledge_base.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="PROVIDES",
            fact=fact_text,
            fact_hash=compute_fact_hash(fact_text),
            source_chunk_uuids=[chunk1.uuid],
        ),
    )

    doc2 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-provenance-doc2"),
    )
    chunk2_uuid = "0000000a-0000-4000-8000-00000000000a"
    updated_text = "Neoncorte offers AI-enhanced screening expertise."
    plan = IngestPersistPlan(
        tenant_id=tenant_id,
        document_uuid=doc2.uuid,
        title="Doc 2",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        source_actor=None,
        content_hash="hash-provenance-doc2-chunk",
        reference_time=REFERENCE_TIME,
        metadata={},
        promoted_metadata={},
        chunk_uuid=chunk2_uuid,
        chunk_content="Neoncorte offers AI-enhanced screening expertise.",
        chunk_index=0,
        chunk_total=1,
        create_document=False,
        prev_chunk_uuid=None,
        entities=[],
        facts=[
            FactWrite(
                action="update",
                fact_uuid=existing.uuid,
                source_entity_uuid=source.uuid,
                target_entity_uuid=target.uuid,
                predicate="PROVIDES",
                fact=updated_text,
                fact_hash=compute_fact_hash(updated_text),
                fact_embedding=None,
            ),
        ],
        mention_entity_uuids=[],
    )

    async def _persist(tx):
        await persist_ingest_plan(tx, plan)

    async with neo4j_driver.session() as session:
        await session.execute_write(_persist)

    fetched = await knowledge_base.get_fact(tenant_id, existing.uuid)
    assert fetched.fact == updated_text
    assert chunk1.uuid in fetched.source_chunk_uuids
    assert chunk2_uuid in fetched.source_chunk_uuids
    assert len(fetched.source_chunk_uuids) == 2


@pytest.mark.integration
async def test_persist_fact_merge_unions_source_chunk_provenance(
        knowledge_base,
        tenant_id,
        neo4j_driver,
):
    doc1 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-merge-provenance-doc1"),
    )
    chunk1 = await knowledge_base.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc1.uuid,
            index=0,
            chunk_total=1,
            content="Alice works at Acme.",
        ),
    )
    source = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice"),
    )
    target = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Acme Corp"),
    )
    fact_text = "Alice works at Acme Corporation."
    existing = await knowledge_base.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="WORKS_AT",
            fact=fact_text,
            fact_hash=compute_fact_hash(fact_text),
            source_chunk_uuids=[chunk1.uuid],
        ),
    )

    doc2 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-merge-provenance-doc2"),
    )
    chunk2_uuid = "0000000b-0000-4000-8000-00000000000b"
    plan = IngestPersistPlan(
        tenant_id=tenant_id,
        document_uuid=doc2.uuid,
        title="Doc 2",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        source_actor=None,
        content_hash="hash-merge-provenance-doc2-chunk",
        reference_time=REFERENCE_TIME,
        metadata={},
        promoted_metadata={},
        chunk_uuid=chunk2_uuid,
        chunk_content="Alice works at Acme Corporation.",
        chunk_index=0,
        chunk_total=1,
        create_document=False,
        prev_chunk_uuid=None,
        entities=[],
        facts=[
            FactWrite(
                action="merge",
                fact_uuid=existing.uuid,
                source_entity_uuid=source.uuid,
                target_entity_uuid=target.uuid,
                predicate="WORKS_AT",
                fact=fact_text,
                fact_hash="",
                fact_embedding=None,
            ),
        ],
        mention_entity_uuids=[],
    )

    async def _persist(tx):
        await persist_ingest_plan(tx, plan)

    async with neo4j_driver.session() as session:
        await session.execute_write(_persist)

    fetched = await knowledge_base.get_fact(tenant_id, existing.uuid)
    assert chunk1.uuid in fetched.source_chunk_uuids
    assert chunk2_uuid in fetched.source_chunk_uuids
    assert len(fetched.source_chunk_uuids) == 2


@pytest.mark.integration
async def test_persist_fact_update_rewires_inverted_endpoints(
        knowledge_base,
        tenant_id,
        neo4j_driver,
):
    doc1 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-rewire-doc1"),
    )
    chunk1 = await knowledge_base.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc1.uuid,
            index=0,
            chunk_total=1,
            content="Partner support details.",
        ),
    )
    company = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Neoncorte Bio"),
    )
    partner = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(canonical_name="NVIDIA Inception"),
    )
    fact_text = "NVIDIA Inception provides GPU ecosystem support to Neoncorte Bio."
    existing = await knowledge_base.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=company.uuid,
            target_entity_uuid=partner.uuid,
            predicate="PROVIDES",
            fact=fact_text,
            fact_hash=compute_fact_hash(fact_text),
            source_chunk_uuids=[chunk1.uuid],
        ),
    )

    doc2 = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-rewire-doc2"),
    )
    chunk2_uuid = "0000000c-0000-4000-8000-00000000000c"
    corrected_text = "NVIDIA Inception provides GPU ecosystem support to Neoncorte Bio."
    plan = IngestPersistPlan(
        tenant_id=tenant_id,
        document_uuid=doc2.uuid,
        title="Doc 2",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        source_actor=None,
        content_hash="hash-rewire-doc2-chunk",
        reference_time=REFERENCE_TIME,
        metadata={},
        promoted_metadata={},
        chunk_uuid=chunk2_uuid,
        chunk_content=corrected_text,
        chunk_index=0,
        chunk_total=1,
        create_document=False,
        prev_chunk_uuid=None,
        entities=[],
        facts=[
            FactWrite(
                action="update",
                fact_uuid=existing.uuid,
                source_entity_uuid=partner.uuid,
                target_entity_uuid=company.uuid,
                predicate="PROVIDES",
                fact=corrected_text,
                fact_hash=compute_fact_hash(corrected_text),
                fact_embedding=None,
            ),
        ],
        mention_entity_uuids=[],
    )

    async def _persist(tx):
        await persist_ingest_plan(tx, plan)

    async with neo4j_driver.session() as session:
        await session.execute_write(_persist)

    fetched = await knowledge_base.get_fact(tenant_id, existing.uuid)
    assert fetched.source_entity_uuid == partner.uuid
    assert fetched.target_entity_uuid == company.uuid
    assert chunk1.uuid in fetched.source_chunk_uuids
    assert chunk2_uuid in fetched.source_chunk_uuids
