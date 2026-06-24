import asyncio

import pytest

from agentmem.api.ingest_lock import TenantIngestLock


@pytest.fixture
def ingest_lock() -> TenantIngestLock:
    return TenantIngestLock()


async def test_try_acquire_succeeds_first_time(ingest_lock):
    assert await ingest_lock.try_acquire("tenant-a") is True


async def test_try_acquire_fails_while_active(ingest_lock):
    assert await ingest_lock.try_acquire("tenant-a") is True
    assert await ingest_lock.try_acquire("tenant-a") is False


async def test_release_allows_reacquire(ingest_lock):
    assert await ingest_lock.try_acquire("tenant-a") is True
    await ingest_lock.release("tenant-a")
    assert await ingest_lock.try_acquire("tenant-a") is True


async def test_different_tenants_acquire_independently(ingest_lock):
    assert await ingest_lock.try_acquire("tenant-a") is True
    assert await ingest_lock.try_acquire("tenant-b") is True


async def test_active_document_uuid_tracked(ingest_lock):
    ingest_lock.set_active_document_uuid("tenant-a", "doc-123")
    assert ingest_lock.active_document_uuid("tenant-a") == "doc-123"
    await ingest_lock.release("tenant-a")
    assert ingest_lock.active_document_uuid("tenant-a") is None


async def test_concurrent_acquire_only_one_succeeds(ingest_lock):
    results = await asyncio.gather(
        ingest_lock.try_acquire("tenant-a"),
        ingest_lock.try_acquire("tenant-a"),
        ingest_lock.try_acquire("tenant-a"),
    )
    assert sum(results) == 1
