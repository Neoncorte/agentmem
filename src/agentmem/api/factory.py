from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.api.knowledge_base import KnowledgeBase
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import DEFAULT_EMBEDDING_DIMENSIONS
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.schema import apply_schema
from agentmem.models.domain_vocabulary import DomainVocabulary
from neo4j import AsyncDriver


def _configure_embedder_dimensions(
        embedder_client: EmbedderClient,
        embedding_dimensions: int,
) -> None:
    apply = getattr(embedder_client, "apply_embedding_dimensions", None)
    if callable(apply):
        apply(embedding_dimensions)


async def create_knowledge_base(
        *,
        driver: AsyncDriver,
        llm_client: LLMClient,
        embedder_client: EmbedderClient,
        embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
        database: str | None = None,
        domain_vocabulary: DomainVocabulary | None = None,
) -> KnowledgeBase:
    """Apply schema, wire dependencies, and return a ready KnowledgeBase instance."""
    _configure_embedder_dimensions(embedder_client, embedding_dimensions)

    graph = GraphSessionFactory(driver, database=database)
    async with graph.session() as session:
        await apply_schema(session, embedding_dimensions=embedding_dimensions)

    return KnowledgeBase(
        graph=graph,
        llm_client=llm_client,
        embedder_client=embedder_client,
        ingest_lock=TenantIngestLock(),
        domain_vocabulary=domain_vocabulary,
    )
