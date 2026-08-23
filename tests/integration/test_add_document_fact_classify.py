import pytest
from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import FactExtractChange
from agentmem.models.fact import FactCreate
from agentmem.pipeline.classify_facts import (
    classify_facts_from_chunk,
    retrieve_candidates_for_changes,
)
from agentmem.pipeline.normalize import compute_fact_hash
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_add_document_invokes_fact_classify_per_chunk(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    calls: list[list] = []

    async def _spy(**kwargs):
        calls.append(kwargs["changes"])
        return await classify_facts_from_chunk(**kwargs)

    monkeypatch.setattr(
        "agentmem.pipeline.ingest.classify_facts_from_chunk",
        _spy,
    )

    content = load_document("multi_section_long.md")
    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Fact classify wiring smoke",
        reference_time=REFERENCE_TIME,
    )

    doc = await graph_store.get_document(tenant_id, report.document_uuid)
    assert len(calls) == doc.chunk_count
    assert doc.chunk_count >= 2
    assert report.facts_created >= 1 or report.facts_merged >= 1
    assert report.facts_rejected == 0


@pytest.mark.integration
async def test_fact_classify_candidate_retrieval_exact_match(
        knowledge_base, graph_store,
        tenant_id,
        replay_embedder,
        neo4j_driver,
):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-fact-classify-exact"),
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
    source = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice"),
    )
    target = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Acme Corp"),
    )
    fact_text = "Alice works at Acme Corporation."
    existing = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="WORKS_AT",
            fact=fact_text,
            fact_hash=compute_fact_hash(fact_text),
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    change = FactExtractChange(
        fact=fact_text,
        source_uuid=source.uuid,
        target_uuid=target.uuid,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_candidates_for_changes(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            [change],
        )

    assert len(candidates) == 1
    assert len(candidates[0]) == 1
    assert candidates[0][0].uuid == existing.uuid
    assert candidates[0][0].predicate == "WORKS_AT"


@pytest.mark.integration
async def test_fact_classify_candidate_retrieval_vector_match(
        knowledge_base, graph_store,
        tenant_id,
        replay_embedder,
        neo4j_driver,
):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-fact-classify-vector"),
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
    source = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Alice"),
    )
    target = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Acme Corp"),
    )
    stored_fact = "Alice works at Acme Corporation."
    query_fact = "Alice is employed at Acme Corporation."
    embedding = (await replay_embedder.embed([stored_fact]))[0]
    existing = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="WORKS_AT",
            fact=stored_fact,
            fact_hash=compute_fact_hash(stored_fact),
            fact_embedding=embedding,
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    change = FactExtractChange(
        fact=query_fact,
        source_uuid=source.uuid,
        target_uuid=target.uuid,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_candidates_for_changes(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            [change],
        )

    assert len(candidates) == 1
    assert len(candidates[0]) == 1
    assert candidates[0][0].uuid == existing.uuid


@pytest.mark.integration
async def test_fact_classify_candidate_retrieval_inverted_exact_match(
        knowledge_base, graph_store,
        tenant_id,
        replay_embedder,
        neo4j_driver,
):
    doc = await graph_store.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-fact-classify-inverted-exact"),
    )
    chunk = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc.uuid,
            index=0,
            chunk_total=1,
            content="Vasya and Petya are friends.",
        ),
    )
    vasya = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Vasya"),
    )
    petya = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Petya"),
    )
    fact_text = "Vasya and Petya are friends."
    existing = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=petya.uuid,
            target_entity_uuid=vasya.uuid,
            predicate="FRIENDS_WITH",
            fact=fact_text,
            fact_hash=compute_fact_hash(fact_text),
            source_chunk_uuids=[chunk.uuid],
        ),
    )
    change = FactExtractChange(
        fact=fact_text,
        source_uuid=vasya.uuid,
        target_uuid=petya.uuid,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_candidates_for_changes(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            [change],
        )

    assert len(candidates) == 1
    assert len(candidates[0]) == 1
    assert candidates[0][0].uuid == existing.uuid
