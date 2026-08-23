from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import (
    DEFAULT_ENTITY_FACTS_LIMIT,
    DEFAULT_GRAPH_HOP_SEED_K,
    DEFAULT_SEARCH_LIMIT,
    DEFAULT_SNIPPET_MAX_CHARS,
)
from agentmem.graph import documents
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.common import (
    require_tenant_id,
    validate_source_actor,
)
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.ingest import IngestReport
from agentmem.models.read import (
    ChunkDetail,
    DocumentWithContent,
    EntityWithFacts,
    FactWithProvenance,
)
from agentmem.models.search import (
    SearchFilters,
    SearchResults,
    SearchScope,
)
from agentmem.pipeline.ingest import run_add_document
from agentmem.read.service import (
    get_chunk_detail,
    get_document_with_content,
    get_entity_with_facts,
    get_fact_with_provenance,
)
from agentmem.search.service import search as run_search
from datetime import datetime
from typing import Any


class KnowledgeBase:
    """Public facade for tenant-scoped ingest, search, and agent read APIs."""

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

    async def delete_document(self, tenant_id: str, uuid: str) -> None:
        tenant_id = require_tenant_id(tenant_id)
        async with self._graph.session() as session:
            await documents.delete_document(session, tenant_id, uuid)

    async def search(
            self,
            query: str,
            *,
            tenant_id: str,
            limit: int = DEFAULT_SEARCH_LIMIT,
            filters: SearchFilters | None = None,
            search_scope: list[SearchScope] | None = None,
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
            snippet_max_chars=snippet_max_chars,
            graph_hop_seed_k=graph_hop_seed_k,
            min_fuzzy_score=min_fuzzy_score,
        )

    async def get_entity(
            self,
            tenant_id: str,
            uuid: str,
            *,
            facts_limit: int = DEFAULT_ENTITY_FACTS_LIMIT,
    ) -> EntityWithFacts:
        tenant_id = require_tenant_id(tenant_id)
        return await get_entity_with_facts(
            self._graph,
            tenant_id,
            uuid,
            facts_limit=facts_limit,
        )

    async def get_fact(self, tenant_id: str, uuid: str) -> FactWithProvenance:
        tenant_id = require_tenant_id(tenant_id)
        return await get_fact_with_provenance(self._graph, tenant_id, uuid)

    async def get_chunk(self, tenant_id: str, uuid: str) -> ChunkDetail:
        tenant_id = require_tenant_id(tenant_id)
        return await get_chunk_detail(self._graph, tenant_id, uuid)

    async def get_document(self, tenant_id: str, uuid: str) -> DocumentWithContent:
        tenant_id = require_tenant_id(tenant_id)
        return await get_document_with_content(self._graph, tenant_id, uuid)
