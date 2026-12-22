import pytest
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    load_document,
)

from agentmem.models.document import DocumentCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import AgentMemValidationError
from agentmem.pipeline import chunking as chunking_module
from agentmem.pipeline.normalize import (
    compute_content_hash,
    normalize_content,
)


@pytest.mark.integration
async def test_duplicate_content_hash_rejected_before_chunking(
    knowledge_base,
    tenant_id,
    monkeypatch,
):
    content = load_document("neoncorte_about.md")

    await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="First ingest",
        reference_time=REFERENCE_TIME,
    )

    chunking_called = False
    original_build = chunking_module.build_chunk_drafts

    async def _spy_build_chunk_drafts(*args, **kwargs):
        nonlocal chunking_called
        chunking_called = True
        return await original_build(*args, **kwargs)

    monkeypatch.setattr(chunking_module, "build_chunk_drafts", _spy_build_chunk_drafts)

    with pytest.raises(AgentMemValidationError, match="already exists"):
        await knowledge_base.add_document(
            content,
            tenant_id=tenant_id,
            content_type=ContentType.MARKDOWN,
            source_type=SourceType.FILE,
            title="Duplicate ingest",
            reference_time=REFERENCE_TIME,
        )

    assert not chunking_called
    assert await count_nodes(knowledge_base._graph, tenant_id, "Document") == 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 1


@pytest.mark.integration
async def test_incomplete_document_from_killed_ingest_is_replaced(
    knowledge_base,
    graph_store,
    tenant_id,
):
    content = load_document("neoncorte_about.md")
    leftover = await graph_store.create_document(
        tenant_id,
        DocumentCreate(
            title="Interrupted ingest",
            content_type=ContentType.MARKDOWN,
            source_type=SourceType.FILE,
            content_hash=compute_content_hash(normalize_content(content, ContentType.MARKDOWN)),
            chunk_count=1,
        ),
    )

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Retried ingest",
        reference_time=REFERENCE_TIME,
    )

    assert report.document_uuid != leftover.uuid
    assert await count_nodes(knowledge_base._graph, tenant_id, "Document") == 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 1
