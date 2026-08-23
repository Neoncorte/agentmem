import pytest

from agentmem.models.document import (
    DocumentCreate,
    DocumentUpdate,
)
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    NotFoundError,
)


@pytest.mark.integration
async def test_create_and_read_document(graph_store, tenant_id):
    data = DocumentCreate(
        title="Test Doc",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        content_hash="hash-create-read",
        chunk_count=1,
    )
    created = await graph_store.create_document(tenant_id, data)

    fetched = await graph_store.get_document(tenant_id, created.uuid)
    assert fetched.uuid == created.uuid
    assert fetched.title == "Test Doc"
    assert fetched.content_type == ContentType.MARKDOWN
    assert fetched.tenant_id == tenant_id
    assert not hasattr(fetched, "content")
    assert "content" not in fetched.model_dump()


@pytest.mark.integration
async def test_update_and_delete_document(graph_store, tenant_id):
    created = await graph_store.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-update-delete"),
    )
    updated = await graph_store.update_document(
        tenant_id,
        created.uuid,
        DocumentUpdate(title="Updated"),
    )
    assert updated.title == "Updated"

    await graph_store.delete_document(tenant_id, created.uuid)
    with pytest.raises(NotFoundError):
        await graph_store.get_document(tenant_id, created.uuid)


@pytest.mark.integration
async def test_create_document_rejects_empty_tenant_id(graph_store):
    with pytest.raises(AgentMemValidationError, match="tenant_id is required"):
        await graph_store.create_document("", DocumentCreate(content_hash="x"))


@pytest.mark.integration
async def test_create_document_rejects_message_without_source_actor(graph_store, tenant_id):
    with pytest.raises(AgentMemValidationError, match="source_actor is required"):
        await graph_store.create_document(
            tenant_id,
            DocumentCreate(
                content_hash="hash-no-actor",
                source_type=SourceType.USER_MESSAGE,
            ),
        )
