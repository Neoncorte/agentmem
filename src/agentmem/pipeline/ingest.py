import asyncio
import logging
import time
import uuid
from datetime import (
    UTC,
    datetime,
)
from typing import Any

from neo4j import AsyncTransaction
from neo4j.exceptions import ConstraintError

from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.graph import (
    documents as graph_documents,
)
from agentmem.graph import (
    entities as graph_entities,
)
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.ingest_persist import (
    IngestPersistPlan,
    persist_ingest_plan,
)
from agentmem.models.common import (
    as_utc,
    validate_index_keys,
)
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    TenantIngestBusyError,
)
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    ClassifiedEntityChange,
    ClassifiedFactChange,
    EntitySummaryChange,
    FactClassifyResult,
    FactExtractResult,
)
from agentmem.models.ingest import IngestReport
from agentmem.pipeline.apply_entity_summary_changes import (
    apply_summary_changes_to_target_entities,
)
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
from agentmem.pipeline.classify_facts import classify_facts_from_chunk
from agentmem.pipeline.entity_rename import guard_extract_renames
from agentmem.pipeline.extract_entities import extract_entities_from_chunk
from agentmem.pipeline.extract_facts import extract_facts_from_chunk
from agentmem.pipeline.generate_entity_summaries import generate_entity_summaries_from_chunk
from agentmem.pipeline.normalize import (
    compute_content_hash,
    normalize_content,
    normalize_entity_name,
)
from agentmem.pipeline.persist_chunk import build_chunk_persist_plan
from agentmem.pipeline.target_entity_set import resolve_extract_entities

logger = logging.getLogger(__name__)


def _elapsed_ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000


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
    domain_vocabulary: DomainVocabulary | None = None,
) -> IngestReport:
    validate_index_keys(index_keys, tenant_id=tenant_id)

    if not await ingest_lock.try_acquire(tenant_id):
        raise TenantIngestBusyError(
            f"Ingest already active for tenant {tenant_id!r}",
            tenant_id=tenant_id,
            active_document_uuid=ingest_lock.active_document_uuid(tenant_id),
        )

    started = time.perf_counter()
    document_uuid: str | None = None
    chunks_persisted = 0

    try:
        normalized = normalize_content(content, content_type)
        if not normalized.strip():
            raise AgentMemValidationError(
                "Document content is empty after normalization",
                tenant_id=tenant_id,
            )

        content_hash = compute_content_hash(normalized)
        async with graph.session() as session:
            # The tenant lock is held, so an incomplete document cannot be an active ingest.
            incomplete_uuid = await graph_documents.find_incomplete_document_uuid(
                session,
                tenant_id,
                content_hash,
            )
            if incomplete_uuid is not None:
                logger.warning(
                    "Removing incomplete document %s of tenant %s left by an interrupted ingest",
                    incomplete_uuid,
                    tenant_id,
                )
                await graph_documents.delete_document(session, tenant_id, incomplete_uuid)

            if await graph_documents.document_exists_by_content_hash(
                session,
                tenant_id,
                content_hash,
            ):
                raise AgentMemValidationError(
                    f"Document with content_hash {content_hash!r} already exists for tenant",
                    tenant_id=tenant_id,
                )

        chunking_started = time.perf_counter()
        chunk_drafts = await build_chunk_drafts(normalized, llm_client=llm_client)
        if not chunk_drafts:
            raise AgentMemValidationError(
                "Document content is empty after normalization",
                tenant_id=tenant_id,
            )
        logger.info(
            "Ingest chunking complete tenant=%s chunks=%d step_time_ms=%.0f",
            tenant_id,
            len(chunk_drafts),
            _elapsed_ms(chunking_started),
        )

        ref_time = as_utc(reference_time) if reference_time is not None else datetime.now(tz=UTC)
        doc_metadata = metadata or {}
        promoted = _build_promoted_metadata(doc_metadata, index_keys or [])

        document_uuid = str(uuid.uuid4())
        prev_chunk_uuid: str | None = None
        prev_chunk_entities: list[CarryOverEntity] = []
        prev_chunk_facts: list[CarryOverFact] = []

        entities_created = 0
        entities_merged = 0
        facts_created = 0
        facts_merged = 0
        warnings: list[str] = []

        for draft in chunk_drafts:
            chunk_uuid = str(uuid.uuid4())

            entity_extract_started = time.perf_counter()
            async with graph.session() as session:
                extract_result = await extract_entities_from_chunk(
                    session=session,
                    graph=graph,
                    llm_client=llm_client,
                    embedder_client=embedder_client,
                    tenant_id=tenant_id,
                    chunk_text=draft.content,
                    prev_chunk_entities=prev_chunk_entities,
                    domain_vocabulary=domain_vocabulary,
                    section_path=draft.section_path,
                )
                warnings.extend(extract_result.warnings)
                logger.info(
                    "Ingest entity extract complete tenant=%s document=%s chunk=%d/%d "
                    "changes=%d warnings=%d step_time_ms=%.0f",
                    tenant_id,
                    document_uuid,
                    draft.index + 1,
                    draft.chunk_total,
                    len(extract_result.changes),
                    len(extract_result.warnings),
                    _elapsed_ms(entity_extract_started),
                )

                name_owners = await graph_entities.find_canonical_name_owners(
                    session,
                    tenant_id,
                    sorted(
                        {
                            normalize_entity_name(change.name)
                            for change in extract_result.changes
                            if change.action == "update" and change.name
                        }
                    ),
                )
                entity_changes, rename_warnings = guard_extract_renames(
                    extract_result.changes,
                    extract_result.carry_over_hint,
                    name_owners,
                )
                warnings.extend(rename_warnings)
                resolved_extract, extract_persist_updates, resolve_warnings = (
                    resolve_extract_entities(
                        entity_changes,
                        extract_result.carry_over_hint,
                    )
                )
                warnings.extend(resolve_warnings)
                insert_changes = [change for change in entity_changes if change.action == "insert"]

                entity_classify_started = time.perf_counter()
                classify_result = await classify_entities_from_chunk(
                    session=session,
                    graph=graph,
                    llm_client=llm_client,
                    embedder_client=embedder_client,
                    tenant_id=tenant_id,
                    insert_changes=insert_changes,
                    resolved_extract=resolved_extract,
                    extract_persist_updates=extract_persist_updates,
                    domain_vocabulary=domain_vocabulary,
                )
            warnings.extend(classify_result.warnings)
            logger.info(
                "Ingest entity classify complete tenant=%s document=%s chunk=%d/%d "
                "classified=%d target_entities=%d warnings=%d step_time_ms=%.0f",
                tenant_id,
                document_uuid,
                draft.index + 1,
                draft.chunk_total,
                len(classify_result.classified),
                len(classify_result.target_entities),
                len(classify_result.warnings),
                _elapsed_ms(entity_classify_started),
            )

            fact_extract_started = time.perf_counter()
            summary_changes: list[EntitySummaryChange] = []
            if not classify_result.target_entities:
                logger.info(
                    "Ingest fact branch skipped tenant=%s document=%s chunk=%d/%d "
                    "empty target entity set",
                    tenant_id,
                    document_uuid,
                    draft.index + 1,
                    draft.chunk_total,
                )
                persist_classified: list[ClassifiedEntityChange] = []
                persist_target_entities: list[CarryOverEntity] = []
                classified_facts: list[ClassifiedFactChange] = []
                target_facts = prev_chunk_facts
            else:
                entity_summary_gen_started = time.perf_counter()

                async def _fact_branch(
                    chunk_text: str,
                    target_entities: list[CarryOverEntity],
                    prev_facts: list[CarryOverFact],
                    section_path: str | None,
                ) -> tuple[FactExtractResult, FactClassifyResult]:
                    extract_result = await extract_facts_from_chunk(
                        llm_client=llm_client,
                        chunk_text=chunk_text,
                        target_entities=target_entities,
                        prev_chunk_facts=prev_facts,
                        domain_vocabulary=domain_vocabulary,
                        section_path=section_path,
                    )
                    async with graph.session() as session:
                        classify_result_local = await classify_facts_from_chunk(
                            session=session,
                            graph=graph,
                            llm_client=llm_client,
                            embedder_client=embedder_client,
                            tenant_id=tenant_id,
                            changes=extract_result.changes,
                            prev_chunk_facts=prev_facts,
                            target_entities=target_entities,
                            domain_vocabulary=domain_vocabulary,
                        )
                    return extract_result, classify_result_local

                async with asyncio.TaskGroup() as task_group:
                    summary_task = task_group.create_task(
                        generate_entity_summaries_from_chunk(
                            llm_client=llm_client,
                            chunk_text=draft.content,
                            target_entities=classify_result.target_entities,
                        ),
                    )
                    fact_task = task_group.create_task(
                        _fact_branch(
                            draft.content,
                            classify_result.target_entities,
                            prev_chunk_facts,
                            draft.section_path,
                        ),
                    )

                fact_extract_result, fact_classify_result = fact_task.result()
                summary_result = summary_task.result()

                warnings.extend(summary_result.warnings)
                logger.info(
                    "Ingest entity summary gen complete tenant=%s document=%s chunk=%d/%d "
                    "changes=%d warnings=%d step_time_ms=%.0f",
                    tenant_id,
                    document_uuid,
                    draft.index + 1,
                    draft.chunk_total,
                    len(summary_result.changes),
                    len(summary_result.warnings),
                    _elapsed_ms(entity_summary_gen_started),
                )

                persist_target_entities = apply_summary_changes_to_target_entities(
                    classify_result.target_entities,
                    summary_result.changes,
                )
                summary_changes = summary_result.changes

                warnings.extend(fact_extract_result.warnings)
                logger.info(
                    "Ingest fact extract complete tenant=%s document=%s chunk=%d/%d "
                    "changes=%d warnings=%d step_time_ms=%.0f",
                    tenant_id,
                    document_uuid,
                    draft.index + 1,
                    draft.chunk_total,
                    len(fact_extract_result.changes),
                    len(fact_extract_result.warnings),
                    _elapsed_ms(fact_extract_started),
                )

                warnings.extend(fact_classify_result.warnings)
                logger.info(
                    "Ingest fact classify complete tenant=%s document=%s chunk=%d/%d "
                    "classified=%d target_facts=%d warnings=%d step_time_ms=%.0f",
                    tenant_id,
                    document_uuid,
                    draft.index + 1,
                    draft.chunk_total,
                    len(fact_classify_result.classified),
                    len(fact_classify_result.target_facts),
                    len(fact_classify_result.warnings),
                    _elapsed_ms(fact_extract_started),
                )
                persist_classified = classify_result.classified
                classified_facts = fact_classify_result.classified
                target_facts = fact_classify_result.target_facts

            chunk_persist_started = time.perf_counter()
            async with graph.session() as session:
                outcome = await build_chunk_persist_plan(
                    session,
                    tenant_id=tenant_id,
                    document_uuid=document_uuid,
                    chunk_uuid=chunk_uuid,
                    chunk_content=draft.content,
                    chunk_index=draft.index,
                    chunk_total=draft.chunk_total,
                    create_document=draft.index == 0,
                    prev_chunk_uuid=prev_chunk_uuid,
                    title=title,
                    content_type=content_type,
                    source_type=source_type,
                    source_actor=source_actor,
                    content_hash=content_hash,
                    reference_time=ref_time,
                    metadata=doc_metadata,
                    promoted_metadata=promoted,
                    classified=persist_classified,
                    target_entities=persist_target_entities,
                    summary_changes=summary_changes,
                    classified_facts=classified_facts,
                    target_facts=target_facts,
                    embedder_client=embedder_client,
                )

            try:
                await graph.execute_write(_persist_tx, outcome.plan)
            except ConstraintError as exc:
                if draft.index == 0:
                    raise AgentMemValidationError(
                        f"Document with content_hash {content_hash!r} already exists for tenant",
                        tenant_id=tenant_id,
                    ) from exc
                raise

            chunks_persisted += 1
            prev_chunk_uuid = chunk_uuid
            prev_chunk_entities = persist_target_entities
            if classify_result.target_entities:
                prev_chunk_facts = target_facts

            entities_created += outcome.entities_created
            entities_merged += outcome.entities_merged
            facts_created += outcome.facts_created
            facts_merged += outcome.facts_merged
            warnings.extend(outcome.warnings)
            logger.info(
                "Ingest chunk persist complete tenant=%s document=%s chunk=%d/%d "
                "entities_created=%d entities_merged=%d facts_created=%d facts_merged=%d "
                "warnings=%d step_time_ms=%.0f",
                tenant_id,
                document_uuid,
                draft.index + 1,
                draft.chunk_total,
                outcome.entities_created,
                outcome.entities_merged,
                outcome.facts_created,
                outcome.facts_merged,
                len(outcome.warnings),
                _elapsed_ms(chunk_persist_started),
            )

        processing_time_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "Ingest complete tenant=%s document=%s chunks=%d "
            "entities_created=%d entities_merged=%d facts_created=%d facts_merged=%d "
            "warnings=%d processing_time_ms=%.0f",
            tenant_id,
            document_uuid,
            chunks_persisted,
            entities_created,
            entities_merged,
            facts_created,
            facts_merged,
            len(warnings),
            processing_time_ms,
        )
        return IngestReport(
            document_uuid=document_uuid,
            entities_created=entities_created,
            entities_merged=entities_merged,
            facts_created=facts_created,
            facts_merged=facts_merged,
            facts_rejected=0,
            warnings=warnings,
            processing_time_ms=processing_time_ms,
        )
    except Exception as exc:
        if document_uuid is not None and chunks_persisted > 0:
            try:
                await _rollback_ingest_document(graph, tenant_id, document_uuid)
            except Exception as rollback_exc:
                logger.exception(
                    "Compensating rollback failed for document %s tenant %s",
                    document_uuid,
                    tenant_id,
                )
                raise exc from rollback_exc
        raise
    finally:
        await ingest_lock.release(tenant_id)


async def _persist_tx(tx: AsyncTransaction, plan: IngestPersistPlan) -> None:
    await persist_ingest_plan(tx, plan)


async def _rollback_ingest_document(
    graph: GraphSessionFactory,
    tenant_id: str,
    document_uuid: str,
) -> None:
    async with graph.session() as session:
        await graph_documents.delete_document(session, tenant_id, document_uuid)


def _build_promoted_metadata(
    metadata: dict[str, Any],
    index_keys: list[str],
) -> dict[str, object]:
    promoted: dict[str, object] = {}
    for key in index_keys:
        if key in metadata:
            promoted[key] = metadata[key]
    return promoted
