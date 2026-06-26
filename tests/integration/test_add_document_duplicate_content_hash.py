import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import AgentMemValidationError
from agentmem.pipeline import chunking as chunking_module
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    load_document,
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
