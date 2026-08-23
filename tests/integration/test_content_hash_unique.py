import pytest

from agentmem.models.document import DocumentCreate
from agentmem.models.errors import AgentMemValidationError


@pytest.mark.integration
async def test_duplicate_content_hash_rejected_within_tenant(graph_store, tenant_id):
    await graph_store.create_document(
        tenant_id,
        DocumentCreate(content_hash="duplicate-hash"),
    )

    with pytest.raises(AgentMemValidationError, match="already exists"):
        await graph_store.create_document(
            tenant_id,
            DocumentCreate(content_hash="duplicate-hash"),
        )


@pytest.mark.integration
async def test_same_content_hash_allowed_in_different_tenants(graph_store):
    doc_a = await graph_store.create_document(
        "tenant-a",
        DocumentCreate(content_hash="shared-hash"),
    )
    doc_b = await graph_store.create_document(
        "tenant-b",
        DocumentCreate(content_hash="shared-hash"),
    )
    assert doc_a.uuid != doc_b.uuid
