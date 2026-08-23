import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.pipeline.extract_facts import extract_facts_from_chunk
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_add_document_invokes_fact_extract_per_chunk(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    calls: list[str] = []

    async def _spy(**kwargs):
        calls.append(kwargs["chunk_text"])
        return await extract_facts_from_chunk(**kwargs)

    monkeypatch.setattr(
        "agentmem.pipeline.ingest.extract_facts_from_chunk",
        _spy,
    )

    content = load_document("multi_section_long.md")
    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Fact extract wiring smoke",
        reference_time=REFERENCE_TIME,
    )

    doc = await graph_store.get_document(tenant_id, report.document_uuid)
    assert len(calls) == doc.chunk_count
    assert doc.chunk_count >= 2
    assert report.facts_created >= 1 or report.facts_merged >= 1
    assert report.facts_rejected == 0
