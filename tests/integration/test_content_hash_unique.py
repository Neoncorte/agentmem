import pytest

from agentmem.models.document import DocumentCreate
from agentmem.models.errors import AgentMemValidationError


@pytest.mark.integration
async def test_duplicate_content_hash_rejected_within_tenant(knowledge_base, tenant_id):
    await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="duplicate-hash"),
    )

    with pytest.raises(AgentMemValidationError, match="already exists"):
        await knowledge_base.create_document(
            tenant_id,
            DocumentCreate(content_hash="duplicate-hash"),
        )


@pytest.mark.integration
async def test_same_content_hash_allowed_in_different_tenants(knowledge_base):
    doc_a = await knowledge_base.create_document(
        "tenant-a",
        DocumentCreate(content_hash="shared-hash"),
    )
    doc_b = await knowledge_base.create_document(
        "tenant-b",
        DocumentCreate(content_hash="shared-hash"),
    )
    assert doc_a.uuid != doc_b.uuid
