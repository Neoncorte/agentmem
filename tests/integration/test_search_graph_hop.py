import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.search import SearchFilters
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_search_graph_hop_disabled_when_seed_k_zero(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    with_hop = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        limit=20,
        graph_hop_seed_k=3,
    )
    without_hop = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        limit=20,
        graph_hop_seed_k=0,
    )

    graph_channels_with = {
        hit.fact_uuid
        for hit in with_hop.facts
        if "graph_hop" in hit.matched_via
    }
    graph_channels_without = {
        hit.fact_uuid
        for hit in without_hop.facts
        if "graph_hop" in hit.matched_via
    }
    assert graph_channels_without == set()
    assert len(with_hop.facts) >= len(without_hop.facts)


@pytest.mark.integration
async def test_search_graph_hop_may_add_graph_discovered_facts(knowledge_base, tenant_id):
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
        limit=20,
        graph_hop_seed_k=3,
    )

    assert results.entities
    graph_facts = [hit for hit in results.facts if "graph_hop" in hit.matched_via]
    if graph_facts:
        assert any("fact_provenance" in channel for hit in results.chunks for channel in [hit.matched_via])


@pytest.mark.integration
async def test_search_graph_hop_respects_metadata_prefilter(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        title="Lignum profile",
        reference_time=REFERENCE_TIME,
    )

    filtered = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id=tenant_id,
        filters=SearchFilters(document_metadata={"missing_key": "missing_value"}),
        limit=20,
        graph_hop_seed_k=3,
    )

    assert filtered.chunks == []
    assert filtered.entities == []
    assert filtered.facts == []


@pytest.mark.integration
async def test_search_graph_hop_tenant_isolation(knowledge_base):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id="tenant-graph-hop-a",
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    visible = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id="tenant-graph-hop-a",
        limit=10,
        graph_hop_seed_k=3,
    )
    hidden = await knowledge_base.search(
        "Lignum biomaterials South Korea",
        tenant_id="tenant-graph-hop-b",
        limit=10,
        graph_hop_seed_k=3,
    )

    assert visible.total_candidates >= 1
    assert hidden.total_candidates == 0
