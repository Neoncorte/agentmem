# Multi-tenancy

> Mandatory `tenant_id` on every operation; in-process ingest serialization.

## Summary

agentmem is multi-tenant by construction. The public API requires `tenant_id`; Cypher matches and writes include it; unique `content_hash` is per tenant. Concurrent `add_document` for the **same** tenant is rejected; different tenants may ingest in parallel.

## Design decisions

- **Fail closed on empty tenant.** `require_tenant_id` strips whitespace and raises `AgentMemValidationError` (`src/agentmem/models/common.py`).
- **In-process lock, not distributed.** `TenantIngestLock` (`src/agentmem/api/ingest_lock.py`) is a process-local `asyncio` registry. Multiple app processes do not coordinate.
- **Isolation is query-scoped**, not a Neo4j multi-database-per-tenant scheme (optional `database=` on `create_knowledge_base` is a Neo4j database name, not a tenant).

## How it works

1. Facade methods call `require_tenant_id` (search does so inside `search/service.py`).
2. Graph helpers take `tenant_id` and put it in `MATCH` / `CREATE` parameters.
3. `add_document` calls `ingest_lock.try_acquire(tenant_id)` before work. `False` → `TenantIngestBusyError` with `tenant_id` and optional `active_document_uuid`.
4. Search and `get_*` do **not** acquire the ingest lock.

```12:18:src/agentmem/api/ingest_lock.py
    async def try_acquire(self, tenant_id: str) -> bool:
        """Mark tenant busy atomically; return False if ingest is already active."""
        async with self._registry_lock:
            if tenant_id in self._active_tenants:
                return False
            self._active_tenants.add(tenant_id)
            return True
```

`create_knowledge_base` constructs a new `TenantIngestLock` per `KnowledgeBase` instance. Two factory calls share a driver but **not** a lock — serialize ingest yourself if that matters.

## Invariants and constraints

1. No public read/write without a non-empty `tenant_id`.
2. One active `add_document` per tenant **per lock instance**.
3. `NotFoundError` is raised for missing UUIDs and for UUIDs that exist only in another tenant (lookup is always `{uuid, tenant_id}`).
4. Duplicate content is unique per `(tenant_id, content_hash)`, not globally.

## Configuration

None. Lock behavior is not a `config.py` constant.

## Related

- [Overview](overview.md)
- [Ingest pipeline](ingest-pipeline.md)
- `tests/unit/test_tenant_guard.py`
- `tests/unit/test_ingest_lock.py`
- `tests/integration/test_tenant_isolation.py`
- `tests/integration/test_search_tenant_isolation.py`
- `tests/integration/test_add_document_lock.py`
