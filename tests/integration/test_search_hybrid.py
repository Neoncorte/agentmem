import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
    load_expected,
)


@pytest.mark.integration
async def test_search_hybrid_entity_hit_merges_channels_and_materializes_chunk(
        knowledge_base,
        tenant_id,
):
    await knowledge_base.add_document(
        load_document("neoncorte_about.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Neoncorte About",
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        "Neoncorte Bio",
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=5,
    )

    assert results.entities
    assert any(
        "Neoncorte" in hit.entity.canonical_name
        for hit in results.entities
    )
    assert any(
        "fulltext" in hit.matched_via or "vector" in hit.matched_via
        for hit in results.entities
    )
    assert results.chunks
    assert any("entity_provenance" in hit.matched_via for hit in results.chunks)


@pytest.mark.integration
async def test_search_hybrid_fact_hit_includes_fulltext_and_materialized_chunk(
        knowledge_base,
        tenant_id,
):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        title="Lignum company profile",
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        search_scope=["facts"],
        limit=5,
    )

    assert results.facts
    assert any("fulltext" in hit.matched_via or "vector" in hit.matched_via for hit in results.facts)
    assert results.chunks
    assert any("fact_provenance" in hit.matched_via for hit in results.chunks)


@pytest.mark.integration
async def test_search_default_scope_includes_structured_and_materialized_chunks(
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

    query = expected["search"]["query"]
    results = await knowledge_base.search(query, tenant_id=tenant_id, limit=10)

    assert results.chunks
    assert results.entities or results.facts
    returned = len(results.chunks) + len(results.entities) + len(results.facts)
    assert results.total_candidates >= returned
    structured_channels = {
        channel
        for hit in results.entities + results.facts
        for channel in hit.matched_via
    }
    assert structured_channels.intersection({"fulltext", "vector"})
