import pytest
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)

from agentmem.models.enums import (
    ContentType,
    SourceType,
)


@pytest.mark.integration
async def test_search_scope_limits_channels(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunks_only = await knowledge_base.search(
        "Lignum biomaterials",
        tenant_id=tenant_id,
        search_scope=["chunks"],
        limit=5,
    )
    assert chunks_only.chunks
    assert chunks_only.entities == []
    assert chunks_only.facts == []

    entities_only = await knowledge_base.search(
        "Lignum biomaterials",
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=5,
    )
    assert entities_only.entities or entities_only.total_candidates == 0
    assert entities_only.facts == []
    if entities_only.entities:
        assert any("entity_provenance" in hit.matched_via for hit in entities_only.chunks)

    entities_and_facts = await knowledge_base.search(
        "Lignum biomaterials",
        tenant_id=tenant_id,
        search_scope=["entities", "facts"],
        limit=5,
    )
    assert (
        entities_and_facts.entities
        or entities_and_facts.facts
        or entities_and_facts.total_candidates == 0
    )
    if entities_and_facts.chunks:
        assert all(
            "entity_provenance" in hit.matched_via or "fact_provenance" in hit.matched_via
            for hit in entities_and_facts.chunks
        )
