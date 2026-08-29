import pytest
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
    load_expected,
)

from agentmem.models.enums import (
    ContentType,
    SourceType,
)


@pytest.mark.integration
async def test_search_rrf_boosts_multi_channel_chunk(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        limit=10,
    )

    assert results.chunks
    multi_channel = [
        hit
        for hit in results.chunks
        if len(set(hit.matched_via) & {"fulltext", "entity_provenance", "fact_provenance"}) >= 2
    ]
    assert multi_channel
    assert results.chunks[0].score >= multi_channel[0].score


@pytest.mark.integration
async def test_search_entity_hit_uses_rrf_score_not_raw_sum(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=10,
    )

    dual_channel = [
        hit for hit in results.entities if set(hit.matched_via) >= {"fulltext", "vector"}
    ]
    if dual_channel:
        hit = dual_channel[0]
        assert hit.score < 1.0


@pytest.mark.integration
async def test_search_fact_hit_source_chunk_populated(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        search_scope=["facts"],
        limit=10,
    )

    assert results.facts
    for hit in results.facts:
        assert hit.source_chunk is not None
        assert hit.source_chunk.content or hit.source_chunk.snippet
        assert hit.source_chunk.citation.chunk_uuid == hit.source_chunk.chunk_uuid
        assert "fact_provenance" in hit.source_chunk.matched_via


@pytest.mark.integration
async def test_search_entities_facts_scope_materializes_without_direct_chunk_fts(
    knowledge_base,
    tenant_id,
):
    expected = load_expected("company_info.yaml")
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        expected["search"]["query"],
        tenant_id=tenant_id,
        search_scope=["entities", "facts"],
        limit=10,
    )

    assert results.entities or results.facts
    assert results.chunks
    assert all(
        "fulltext" not in hit.matched_via
        or "entity_provenance" in hit.matched_via
        or "fact_provenance" in hit.matched_via
        for hit in results.chunks
    )
