import pytest

from agentmem.models.document import (
    DocumentCreate,
    DocumentUpdate,
)
from agentmem.models.enums import (
    ContentType,
    DocumentStatus,
    SourceType,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    NotFoundError,
)


@pytest.mark.integration
async def test_create_and_read_document(knowledge_base, tenant_id):
    data = DocumentCreate(
        title="Test Doc",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        content_hash="hash-create-read",
        chunk_count=1,
    )
    created = await knowledge_base.create_document(tenant_id, data)

    fetched = await knowledge_base.get_document(tenant_id, created.uuid)
    assert fetched.uuid == created.uuid
    assert fetched.title == "Test Doc"
    assert fetched.content_type == ContentType.MARKDOWN
    assert fetched.tenant_id == tenant_id
    assert not hasattr(fetched, "content")
    assert "content" not in fetched.model_dump()


@pytest.mark.integration
async def test_update_and_delete_document(knowledge_base, tenant_id):
    created = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-update-delete"),
    )
    updated = await knowledge_base.update_document(
        tenant_id,
        created.uuid,
        DocumentUpdate(title="Updated", status=DocumentStatus.COMPLETED),
    )
    assert updated.title == "Updated"
    assert updated.status == DocumentStatus.COMPLETED

    await knowledge_base.delete_document(tenant_id, created.uuid)
    with pytest.raises(NotFoundError):
        await knowledge_base.get_document(tenant_id, created.uuid)


@pytest.mark.integration
async def test_create_document_rejects_empty_tenant_id(knowledge_base):
    with pytest.raises(AgentMemValidationError, match="tenant_id is required"):
        await knowledge_base.create_document("", DocumentCreate(content_hash="x"))


@pytest.mark.integration
async def test_create_document_rejects_message_without_source_actor(knowledge_base, tenant_id):
    with pytest.raises(AgentMemValidationError, match="source_actor is required"):
        await knowledge_base.create_document(
            tenant_id,
            DocumentCreate(
                content_hash="hash-no-actor",
                source_type=SourceType.USER_MESSAGE,
            ),
        )
