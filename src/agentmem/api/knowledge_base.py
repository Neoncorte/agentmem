import time
from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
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
from agentmem.models.common import (
    require_tenant_id,
    validate_source_actor,
)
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
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import TenantIngestBusyError
from agentmem.models.fact import (
    Fact,
    FactCreate,
    FactUpdate,
)
from agentmem.models.ingest import IngestReport
from datetime import datetime
from typing import Any


class KnowledgeBase:
    """Public facade for tenant-scoped graph CRUD and stub document ingest."""

    def __init__(
            self,
            *,
            graph: GraphSessionFactory,
            llm_client: LLMClient,
            embedder_client: EmbedderClient,
            ingest_lock: TenantIngestLock | None = None,
    ) -> None:
        self._graph = graph
        self.llm_client = llm_client
        self.embedder_client = embedder_client
        self._ingest_lock = ingest_lock or TenantIngestLock()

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

    async def add_document(
            self,
            content: str,
            *,
            tenant_id: str,
            content_type: ContentType | str = ContentType.MARKDOWN,
            source_type: SourceType | str = SourceType.FILE,
            source_actor: str | None = None,
            title: str | None = None,
            metadata: dict[str, Any] | None = None,
            index_keys: list[str] | None = None,
            reference_time: datetime | None = None,
            idempotency_key: str | None = None,
            force: bool = False,
            chunks: list[str] | None = None,
    ) -> IngestReport:
        del content, title, metadata, index_keys, reference_time, idempotency_key, force, chunks

        tenant_id = require_tenant_id(tenant_id)
        if isinstance(content_type, str):
            content_type = ContentType(content_type)
        if isinstance(source_type, str):
            source_type = SourceType(source_type)
        validate_source_actor(source_type.value, source_actor, tenant_id=tenant_id)

        if not await self._ingest_lock.try_acquire(tenant_id):
            raise TenantIngestBusyError(
                f"Ingest already active for tenant {tenant_id!r}",
                tenant_id=tenant_id,
                active_document_uuid=self._ingest_lock.active_document_uuid(tenant_id),
            )

        started = time.perf_counter()
        try:
            return IngestReport(
                document_uuid="",
                status="stub",
                processing_time_ms=(time.perf_counter() - started) * 1000,
            )
        finally:
            await self._ingest_lock.release(tenant_id)
