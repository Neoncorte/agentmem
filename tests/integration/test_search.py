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
async def test_search_default_scope_returns_all_channels(knowledge_base, tenant_id):
    expected = load_expected("company_info.yaml")
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        title="Lignum company profile",
        reference_time=REFERENCE_TIME,
    )

    query = expected["search"]["query"]
    results = await knowledge_base.search(query, tenant_id=tenant_id, limit=5)

    assert results.total_candidates >= expected["search"]["top_chunk_uuids_min"]
    assert len(results.chunks) >= 1
    assert results.entities or results.facts or results.chunks
    snippet_blob = " ".join(hit.snippet or hit.content for hit in results.chunks)
    for needle in expected["search"]["top_chunks_contain"]:
        assert needle.lower() in snippet_blob.lower()


@pytest.mark.integration
async def test_search_chunk_hits_include_citation_context(knowledge_base, tenant_id):
    await knowledge_base.add_document(
        load_document("neoncorte_about.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Neoncorte About",
        reference_time=REFERENCE_TIME,
    )

    results = await knowledge_base.search("enzyme engineering", tenant_id=tenant_id, limit=3)
    assert results.chunks
    hit = results.chunks[0]
    assert hit.citation.document_title == "Neoncorte About"
    assert hit.citation.chunk_index == 0
    assert hit.citation.chunk_total == 1
