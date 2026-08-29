import asyncio

import pytest

from agentmem.models.document import DocumentCreate
from agentmem.models.errors import TenantIngestBusyError
from agentmem.models.ingest import IngestReport


@pytest.mark.integration
async def test_search_during_active_ingest_completes_without_lock(
    knowledge_base, graph_store, tenant_id
):
    hold = asyncio.Event()
    release = asyncio.Event()

    original = knowledge_base.add_document

    async def holding_add_document(content: str, **kwargs):
        tenant = kwargs["tenant_id"]
        if not await knowledge_base._ingest_lock.try_acquire(tenant):
            raise TenantIngestBusyError(
                f"Ingest already active for tenant {tenant!r}",
                tenant_id=tenant,
                active_document_uuid=knowledge_base._ingest_lock.active_document_uuid(tenant),
            )
        try:
            hold.set()
            await release.wait()
            return IngestReport(document_uuid="")
        finally:
            await knowledge_base._ingest_lock.release(tenant)

    knowledge_base.add_document = holding_add_document
    try:
        await graph_store.create_document(
            tenant_id,
            DocumentCreate(content_hash="hash-search-during-ingest"),
        )

        ingest_task = asyncio.create_task(
            knowledge_base.add_document("body", tenant_id=tenant_id),
        )
        await asyncio.wait_for(hold.wait(), timeout=2.0)

        results = await asyncio.wait_for(
            knowledge_base.search(
                "Lignum biomaterials",
                tenant_id=tenant_id,
                search_scope=["chunks"],
                limit=5,
            ),
            timeout=0.5,
        )
        assert results.total_candidates == 0

        release.set()
        await asyncio.wait_for(ingest_task, timeout=2.0)
    finally:
        knowledge_base.add_document = original
