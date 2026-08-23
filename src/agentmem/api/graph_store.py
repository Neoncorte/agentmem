"""Internal graph CRUD facade for tests and low-level tooling.

Not part of the public agent-facing KnowledgeBase API.
"""

from agentmem.graph import (
    chunk_links,
    chunks,
    documents,
    entities,
    facts,
)
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.chunk import (
    Chunk,
    ChunkCreate,
    ChunkUpdate,
)
from agentmem.models.common import require_tenant_id
from agentmem.models.document import (
    Document,
    DocumentCreate,
    DocumentUpdate,
)
from agentmem.models.entity import (
    Entity,
    EntityCreate,
    EntityUpdate,
)
from agentmem.models.fact import (
    Fact,
    FactCreate,
    FactUpdate,
)


class GraphStore:
    """Tenant-scoped direct graph CRUD used by tests and internal callers."""

    def __init__(self, graph: GraphSessionFactory) -> None:
        self._graph = graph

    async def create_document(self, tenant_id: str, data: DocumentCreate) -> Document:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await documents.create_document(session, tenant_id, data)

    async def get_document(self, tenant_id: str, uuid: str) -> Document:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await documents.get_document(session, tenant_id, uuid)

    async def update_document(
            self,
            tenant_id: str,
            uuid: str,
            data: DocumentUpdate,
    ) -> Document:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await documents.update_document(session, tenant_id, uuid, data)

    async def delete_document(self, tenant_id: str, uuid: str) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await documents.delete_document(session, tenant_id, uuid)

    async def create_chunk(self, tenant_id: str, data: ChunkCreate) -> Chunk:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await chunks.create_chunk(session, tenant_id, data)

    async def get_chunk(self, tenant_id: str, uuid: str) -> Chunk:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await chunks.get_chunk(session, tenant_id, uuid)

    async def update_chunk(self, tenant_id: str, uuid: str, data: ChunkUpdate) -> Chunk:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await chunks.update_chunk(session, tenant_id, uuid, data)

    async def delete_chunk(self, tenant_id: str, uuid: str) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await chunks.delete_chunk(session, tenant_id, uuid)

    async def link_document_chunks(
            self,
            tenant_id: str,
            document_uuid: str,
            chunk_uuids: list[str],
    ) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await chunk_links.link_document_chunks(
                session,
                tenant_id,
                document_uuid,
                chunk_uuids,
            )

    async def list_chunks_for_document(
            self,
            tenant_id: str,
            document_uuid: str,
    ) -> list[Chunk]:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await chunks.list_chunks_for_document(session, tenant_id, document_uuid)

    async def create_entity(self, tenant_id: str, data: EntityCreate) -> Entity:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await entities.create_entity(session, tenant_id, data)

    async def get_entity(self, tenant_id: str, uuid: str) -> Entity:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await entities.get_entity(session, tenant_id, uuid)

    async def update_entity(self, tenant_id: str, uuid: str, data: EntityUpdate) -> Entity:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await entities.update_entity(session, tenant_id, uuid, data)

    async def delete_entity(self, tenant_id: str, uuid: str) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await entities.delete_entity(session, tenant_id, uuid)

    async def create_fact(self, tenant_id: str, data: FactCreate) -> Fact:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await facts.create_fact(session, tenant_id, data)

    async def get_fact(self, tenant_id: str, uuid: str) -> Fact:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await facts.get_fact(session, tenant_id, uuid)

    async def update_fact(self, tenant_id: str, uuid: str, data: FactUpdate) -> Fact:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            return await facts.update_fact(session, tenant_id, uuid, data)

    async def delete_fact(self, tenant_id: str, uuid: str) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await facts.delete_fact(session, tenant_id, uuid)
