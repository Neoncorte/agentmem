import pytest

from agentmem.config import (
    MIN_FUZZY_SCORE,
    RELATIVE_CUTOFF,
)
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
async def test_search_total_candidates_counts_pre_cutoff_pool(knowledge_base, tenant_id):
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
        limit=10,
    )

    returned = len(results.chunks) + len(results.entities) + len(results.facts)
    assert results.total_candidates >= returned
    assert results.total_candidates >= expected["search"]["top_chunk_uuids_min"]


@pytest.mark.integration
async def test_search_relative_cutoff_excludes_weak_tail(knowledge_base, tenant_id):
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
    )

    if results.entities:
        top_score = results.entities[0].score
        assert all(hit.score >= top_score * RELATIVE_CUTOFF for hit in results.entities)
    if results.facts:
        top_score = results.facts[0].score
        assert all(hit.score >= top_score * RELATIVE_CUTOFF for hit in results.facts)


@pytest.mark.integration
async def test_search_chunks_only_uses_fuzzy_scores_and_cutoff(
        knowledge_base,
        tenant_id,
):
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
        search_scope=["chunks"],
        limit=10,
    )

    assert results.chunks
    assert results.entities == []
    assert results.facts == []
    for hit in results.chunks:
        assert 0.0 <= hit.score <= 1.0
        assert hit.score >= MIN_FUZZY_SCORE
    top_score = results.chunks[0].score
    assert all(hit.score >= top_score * RELATIVE_CUTOFF for hit in results.chunks)
