import pytest

from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.errors import NotFoundError


@pytest.mark.integration
async def test_document_not_visible_across_tenants(knowledge_base):
    created = await knowledge_base.create_document(
        "tenant-a",
        DocumentCreate(content_hash="hash-cross-tenant-doc"),
    )

    with pytest.raises(NotFoundError):
        await knowledge_base.get_document("tenant-b", created.uuid)


@pytest.mark.integration
async def test_entity_not_visible_across_tenants(knowledge_base):
    created = await knowledge_base.create_entity(
        "tenant-a",
        EntityCreate(canonical_name="Hidden Entity"),
    )

    with pytest.raises(NotFoundError):
        await knowledge_base.get_entity("tenant-b", created.uuid)
