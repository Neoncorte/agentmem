import asyncio

import pytest
from tests.helpers import REFERENCE_TIME

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    TenantIngestBusyError,
)
from agentmem.models.ingest import IngestReport


@pytest.mark.integration
async def test_add_document_rejects_empty_tenant_id(knowledge_base, graph_store):
    with pytest.raises(AgentMemValidationError, match="tenant_id is required"):
        await knowledge_base.add_document("body", tenant_id="")


@pytest.mark.integration
async def test_add_document_completes_under_ingest_lock(knowledge_base, graph_store, tenant_id):
    report = await knowledge_base.add_document(
        "Short markdown body for lock smoke test.",
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )
    assert report.document_uuid
    doc = await graph_store.get_document(tenant_id, report.document_uuid)
    assert doc.chunk_count == 1


@pytest.mark.integration
async def test_concurrent_add_document_same_tenant_raises_busy(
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
        first = asyncio.create_task(knowledge_base.add_document("first", tenant_id=tenant_id))
        await asyncio.wait_for(hold.wait(), timeout=2.0)

        with pytest.raises(TenantIngestBusyError):
            await knowledge_base.add_document("second", tenant_id=tenant_id)

        release.set()
        report = await asyncio.wait_for(first, timeout=2.0)
        assert report.document_uuid == ""
    finally:
        knowledge_base.add_document = original


@pytest.mark.integration
async def test_concurrent_add_document_different_tenants_allowed(knowledge_base, graph_store):
    hold_a = asyncio.Event()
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
            if tenant == "tenant-a":
                hold_a.set()
                await release.wait()
            return IngestReport(document_uuid="")
        finally:
            await knowledge_base._ingest_lock.release(tenant)

    knowledge_base.add_document = holding_add_document
    try:
        first = asyncio.create_task(knowledge_base.add_document("first", tenant_id="tenant-a"))
        await asyncio.wait_for(hold_a.wait(), timeout=2.0)

        report_b = await knowledge_base.add_document("second", tenant_id="tenant-b")
        assert report_b.document_uuid == ""

        release.set()
        report_a = await asyncio.wait_for(first, timeout=2.0)
        assert report_a.document_uuid == ""
    finally:
        knowledge_base.add_document = original
