from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import (
    DEFAULT_GRAPH_HOP_SEED_K,
    DEFAULT_SEARCH_LIMIT,
    DEFAULT_SNIPPET_MAX_CHARS,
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
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.entity import (
    Entity,
    EntityCreate,
    EntityUpdate,
)
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.fact import (
    Fact,
    FactCreate,
    FactUpdate,
)
from agentmem.models.ingest import IngestReport
from agentmem.models.search import (
    SearchFilters,
    SearchResults,
    SearchScope,
)
from agentmem.pipeline.ingest import run_add_document
from agentmem.search.service import search as run_search
from datetime import datetime
from typing import Any


class KnowledgeBase:
    """Public facade for tenant-scoped graph CRUD, ingest, and search."""

    def __init__(
            self,
            *,
            graph: GraphSessionFactory,
            llm_client: LLMClient,
            embedder_client: EmbedderClient,
            ingest_lock: TenantIngestLock | None = None,
            domain_vocabulary: DomainVocabulary | None = None,
    ) -> None:
        self._graph = graph
        self.llm_client = llm_client
        self.embedder_client = embedder_client
        self._ingest_lock = ingest_lock or TenantIngestLock()
        self._domain_vocabulary = (
            None if domain_vocabulary is None or domain_vocabulary.is_empty()
            else domain_vocabulary
        )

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
    ) -> IngestReport:
        del idempotency_key, force

        tenant_id = require_tenant_id(tenant_id)
        if isinstance(content_type, str):
            content_type = ContentType(content_type)
        if isinstance(source_type, str):
            source_type = SourceType(source_type)
        validate_source_actor(source_type.value, source_actor, tenant_id=tenant_id)

        return await run_add_document(
            graph=self._graph,
            llm_client=self.llm_client,
            embedder_client=self.embedder_client,
            ingest_lock=self._ingest_lock,
            domain_vocabulary=self._domain_vocabulary,
            content=content,
            tenant_id=tenant_id,
            content_type=content_type,
            source_type=source_type,
            source_actor=source_actor,
            title=title,
            metadata=metadata,
            index_keys=index_keys,
            reference_time=reference_time,
        )

    async def search(
            self,
            query: str,
            *,
            tenant_id: str,
            limit: int = DEFAULT_SEARCH_LIMIT,
            filters: SearchFilters | None = None,
            search_scope: list[SearchScope] | None = None,
            center_entity_uuid: str | None = None,
            expand_adjacent_chunks: bool = False,
            snippet_max_chars: int = DEFAULT_SNIPPET_MAX_CHARS,
            graph_hop_seed_k: int = DEFAULT_GRAPH_HOP_SEED_K,
            min_fuzzy_score: float | None = None,
    ) -> SearchResults:
        return await run_search(
            self._graph,
            self.embedder_client,
            query,
            tenant_id=tenant_id,
            limit=limit,
            filters=filters,
            search_scope=search_scope,
            center_entity_uuid=center_entity_uuid,
            expand_adjacent_chunks=expand_adjacent_chunks,
            snippet_max_chars=snippet_max_chars,
            graph_hop_seed_k=graph_hop_seed_k,
            min_fuzzy_score=min_fuzzy_score,
        )
