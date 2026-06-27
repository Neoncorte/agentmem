from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import ENTITY_CANDIDATE_K
from agentmem.graph import entities as graph_entities
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyCandidate,
    EntityClassifyLLMItem,
    EntityClassifyLLMResponse,
    EntityClassifyResult,
    EntityExtractChange,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.prompts.entity_classify import build_entity_classify_messages
from agentmem.pipeline.short_id import (
    build_classify_id_mapper,
)
from agentmem.pipeline.target_entity_set import build_chunk_target_entity_set
from agentmem.pipeline.validate_entity_classify import (
    remap_classify_llm_ids,
    validate_entity_classify_batch,
)
from neo4j import AsyncSession


async def retrieve_candidates_for_changes(
        session: AsyncSession,
        embedder_client: EmbedderClient,
        tenant_id: str,
        changes: list[EntityExtractChange],
        *,
        k: int = ENTITY_CANDIDATE_K,
) -> list[list[EntityClassifyCandidate]]:
    if not changes:
        return []

    names = [change.name.strip() for change in changes]
    embeddings = await embedder_client.embed(names)
    candidates_by_change: list[list[EntityClassifyCandidate]] = []

    for change, name, query_embedding in zip(changes, names, embeddings, strict=True):
        normalized = normalize_entity_name(change.name)
        candidates = await graph_entities.retrieve_entity_candidates(
            session,
            tenant_id,
            normalized,
            query_embedding,
            k=k,
        )
        candidates_by_change.append(candidates)

    return candidates_by_change


def _build_matched_entities(
        prev_chunk_entities: list[CarryOverEntity],
        candidates_by_change: list[list[EntityClassifyCandidate]],
) -> dict[str, CarryOverEntity | EntityClassifyCandidate]:
    matched: dict[str, CarryOverEntity | EntityClassifyCandidate] = {}
    for entity in prev_chunk_entities:
        matched[entity.uuid] = entity
    for candidates in candidates_by_change:
        for candidate in candidates:
            matched[candidate.uuid] = candidate
    return matched


def _align_classify_response(
        entities: list[EntityClassifyLLMItem],
        changes: list[EntityExtractChange],
) -> tuple[list[EntityClassifyLLMItem], list[str]]:
    warnings: list[str] = []
    expected = len(changes)
    actual = len(entities)
    if actual == expected:
        return entities, warnings

    warnings.append(
        f"Classify batch size mismatch: expected {expected} items, got {actual}",
    )
    if actual > expected:
        surplus = actual - expected
        warnings.append(f"Classify batch rejected {surplus} surplus item(s)")
        return entities[:expected], warnings

    for index in range(actual, expected):
        warnings.append(
            f"Classify batch missing item for change {changes[index].name!r} "
            f"(index {index})",
        )
    return entities, warnings


async def classify_entities_from_chunk(
        *,
        session: AsyncSession,
        llm_client: LLMClient,
        embedder_client: EmbedderClient,
        tenant_id: str,
        changes: list[EntityExtractChange],
        prev_chunk_entities: list[CarryOverEntity],
) -> EntityClassifyResult:
    if not changes:
        return EntityClassifyResult(
            target_entities=list(prev_chunk_entities),
            classified=[],
        )

    candidates_by_change = await retrieve_candidates_for_changes(
        session,
        embedder_client,
        tenant_id,
        changes,
    )
    flat_candidates = [
        candidate
        for candidates in candidates_by_change
        for candidate in candidates
    ]
    id_mapper = build_classify_id_mapper(
        flat_candidates,
        prev_chunk_entities,
        changes,
    )
    matched_entities = _build_matched_entities(
        prev_chunk_entities,
        candidates_by_change,
    )
    entity_types = await graph_entities.list_distinct_entity_types(session, tenant_id)

    messages = build_entity_classify_messages(
        changes,
        candidates_by_change,
        id_mapper,
        entity_types,
    )
    response = await llm_client.complete_json(messages, EntityClassifyLLMResponse)
    aligned_entities, batch_warnings = _align_classify_response(response.entities, changes)
    remapped = remap_classify_llm_ids(aligned_entities, id_mapper)
    classified, validation_warnings = validate_entity_classify_batch(
        remapped,
        id_mapper=id_mapper,
        matched_entities=matched_entities,
    )
    warnings = batch_warnings + validation_warnings
    target_entities = build_chunk_target_entity_set(
        prev_chunk_entities,
        changes,
        classified,
        matched_entities=matched_entities,
    )
    return EntityClassifyResult(
        target_entities=target_entities,
        classified=classified,
        warnings=warnings,
    )
