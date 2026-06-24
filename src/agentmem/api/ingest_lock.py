import asyncio


class TenantIngestLock:
    """In-process fail-fast gate per tenant for add_document serialization."""

    def __init__(self) -> None:
        self._registry_lock = asyncio.Lock()
        self._active_tenants: set[str] = set()
        self._active_document_uuid: dict[str, str | None] = {}

    async def try_acquire(self, tenant_id: str) -> bool:
        """Mark tenant busy atomically; return False if ingest is already active."""
        async with self._registry_lock:
            if tenant_id in self._active_tenants:
                return False
            self._active_tenants.add(tenant_id)
            return True

    def active_document_uuid(self, tenant_id: str) -> str | None:
        return self._active_document_uuid.get(tenant_id)

    def set_active_document_uuid(self, tenant_id: str, document_uuid: str | None) -> None:
        if document_uuid is None:
            self._active_document_uuid.pop(tenant_id, None)
        else:
            self._active_document_uuid[tenant_id] = document_uuid

    async def release(self, tenant_id: str) -> None:
        async with self._registry_lock:
            self._active_tenants.discard(tenant_id)
            self._active_document_uuid.pop(tenant_id, None)
