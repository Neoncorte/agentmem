import time
import uuid
from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.graph import facts as graph_facts
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.ingest_persist import (
    IngestPersistPlan,
    persist_ingest_plan,
)
from agentmem.models.common import validate_index_keys
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    TenantIngestBusyError,
)
from agentmem.models.ingest import IngestReport
from agentmem.pipeline.chunking import build_single_chunk
from agentmem.pipeline.extract import extract_from_chunk
from agentmem.pipeline.normalize import (
    compute_content_hash,
    normalize_content,
)
from agentmem.pipeline.persist_chunk import build_chunk_persist_plan
from datetime import (
    UTC,
    datetime,
)
from neo4j import AsyncTransaction
from neo4j.exceptions import ConstraintError
from typing import Any


async def run_add_document(
        *,
        graph: GraphSessionFactory,
        llm_client: LLMClient,
        embedder_client: EmbedderClient,
        ingest_lock: TenantIngestLock,
        content: str,
        tenant_id: str,
        content_type: ContentType,
        source_type: SourceType,
        source_actor: str | None,
        title: str | None,
        metadata: dict[str, Any] | None,
        index_keys: list[str] | None,
        reference_time: datetime | None,
        chunks: list[str] | None,
) -> IngestReport:
    if chunks is not None and len(chunks) != 1:
        raise AgentMemValidationError(
            "Phase 1 accepts exactly one pre-chunked content element",
            tenant_id=tenant_id,
        )

    validate_index_keys(index_keys, tenant_id=tenant_id)

    if not await ingest_lock.try_acquire(tenant_id):
        raise TenantIngestBusyError(
            f"Ingest already active for tenant {tenant_id!r}",
            tenant_id=tenant_id,
            active_document_uuid=ingest_lock.active_document_uuid(tenant_id),
        )

    started = time.perf_counter()
    try:
        raw_content = chunks[0] if chunks is not None else content
        normalized = normalize_content(raw_content, content_type)
        content_hash = compute_content_hash(normalized)
        chunk_draft = build_single_chunk(normalized)
        ref_time = reference_time or datetime.now(tz=UTC)
        doc_metadata = metadata or {}
        promoted = _build_promoted_metadata(doc_metadata, index_keys or [])

        document_uuid = str(uuid.uuid4())
        chunk_uuid = str(uuid.uuid4())

        async with graph.session() as session:
            existing_predicates = await graph_facts.list_distinct_predicates(
                session,
                tenant_id,
            )
            extraction = await extract_from_chunk(
                llm_client=llm_client,
                chunk_text=chunk_draft.content,
                reference_time=ref_time,
                existing_predicates=existing_predicates,
            )
            outcome = await build_chunk_persist_plan(
                session,
                tenant_id=tenant_id,
                document_uuid=document_uuid,
                chunk_uuid=chunk_uuid,
                chunk_content=chunk_draft.content,
                title=title,
                content_type=content_type,
                source_type=source_type,
                source_actor=source_actor,
                content_hash=content_hash,
                reference_time=ref_time,
                metadata=doc_metadata,
                promoted_metadata=promoted,
                extraction=extraction,
                embedder_client=embedder_client,
            )

        try:
            await graph.execute_write(_persist_tx, outcome.plan)
        except ConstraintError as exc:
            raise AgentMemValidationError(
                f"Document with content_hash {content_hash!r} already exists for tenant",
                tenant_id=tenant_id,
            ) from exc

        return IngestReport(
            document_uuid=document_uuid,
            entities_created=outcome.entities_created,
            entities_merged=outcome.entities_merged,
            facts_created=outcome.facts_created,
            facts_merged=outcome.facts_merged,
            facts_rejected=outcome.facts_rejected,
            warnings=outcome.warnings,
            processing_time_ms=(time.perf_counter() - started) * 1000,
        )
    finally:
        await ingest_lock.release(tenant_id)


async def _persist_tx(tx: AsyncTransaction, plan: IngestPersistPlan) -> None:
    await persist_ingest_plan(tx, plan)


def _build_promoted_metadata(
        metadata: dict[str, Any],
        index_keys: list[str],
) -> dict[str, object]:
    promoted: dict[str, object] = {}
    for key in index_keys:
        if key in metadata:
            promoted[key] = metadata[key]
    return promoted
