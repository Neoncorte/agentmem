from neo4j import AsyncSession

from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import (
    ENTITY_CANDIDATE_K,
    ENTITY_SAME_NAME_CANDIDATE_LIMIT,
)
from agentmem.graph import entities as graph_entities
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.entity import Entity
from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityClassifyLLMItem,
    EntityClassifyLLMResponse,
    EntityClassifyResult,
    EntityExtractChange,
)
from agentmem.models.search import EntityHit
from agentmem.pipeline.classify_candidates import (
    EXACT_MATCH_SIMILARITY_SCORE,
    classify_candidate_fetch_limit,
    select_classify_candidates,
)
from agentmem.pipeline.domain_vocabulary import merge_recommended_vocab
from agentmem.pipeline.normalize import (
    entity_embedding_text,
    normalize_entity_name,
)
from agentmem.pipeline.prompts.entity_classify import build_entity_classify_messages
from agentmem.pipeline.short_id import (
    build_classify_id_mapper,
)
from agentmem.pipeline.target_entity_set import build_chunk_target_entity_set
from agentmem.pipeline.validate_entity_classify import (
    remap_classify_llm_ids,
    validate_entity_classify_batch,
)
from agentmem.search.service import search as run_search


def _entity_to_classify_candidate(
    entity: Entity,
    *,
    similarity_score: float | None = None,
) -> EntityClassifyCandidate:
    return EntityClassifyCandidate(
        uuid=entity.uuid,
        name=entity.canonical_name,
        qualifier=entity.qualifier,
        summary=entity.summary,
        entity_type=entity.entity_type,
        similarity_score=similarity_score,
    )


def _entity_hit_to_classify_candidate(hit: EntityHit) -> EntityClassifyCandidate:
    if hit.vector_score is None:
        raise ValueError(
            f"Entity classify candidate {hit.entity.uuid!r} missing vector_score",
        )
    return EntityClassifyCandidate(
        uuid=hit.entity.uuid,
        name=hit.entity.canonical_name,
        qualifier=hit.entity.qualifier,
        summary=hit.entity.summary,
        entity_type=hit.entity.entity_type,
        similarity_score=hit.vector_score,
    )


async def _vector_entity_candidates(
    graph: GraphSessionFactory,
    embedder_client: EmbedderClient,
    tenant_id: str,
    name: str,
    *,
    k: int = ENTITY_CANDIDATE_K,
) -> list[EntityClassifyCandidate]:
    results = await run_search(
        graph,
        embedder_client,
        name,
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=classify_candidate_fetch_limit(k),
        graph_hop_seed_k=0,
        materialize_chunk_hits=False,
    )
    hits = results.entities
    vector_hits = [hit for hit in hits if hit.vector_score is not None]
    selected = select_classify_candidates(
        vector_hits,
        score_fn=lambda hit: hit.score,
        k=k,
    )
    return [_entity_hit_to_classify_candidate(hit) for hit in selected]


async def _same_name_candidates(
    session: AsyncSession,
    tenant_id: str,
    normalized_name: str,
) -> tuple[list[EntityClassifyCandidate], bool]:
    """Return same-name candidates and whether any of them matched by canonical name."""
    entities = await graph_entities.find_entities_by_normalized_name(
        session,
        tenant_id,
        normalized_name,
        limit=ENTITY_SAME_NAME_CANDIDATE_LIMIT,
    )
    candidates = [
        _entity_to_classify_candidate(
            entity,
            similarity_score=EXACT_MATCH_SIMILARITY_SCORE,
        )
        for entity in entities
    ]
    has_canonical_match = any(
        normalize_entity_name(entity.canonical_name) == normalized_name for entity in entities
    )
    return candidates, has_canonical_match


async def _entity_candidates(
    session: AsyncSession,
    graph: GraphSessionFactory,
    embedder_client: EmbedderClient,
    tenant_id: str,
    normalized_name: str,
    query_text: str,
    *,
    k: int,
) -> list[EntityClassifyCandidate]:
    """Collect every same-name entity, plus similar ones unless a canonical name matched.

    An alias alone is weak evidence: it may belong to a different entity.
    """
    candidates, has_canonical_match = await _same_name_candidates(
        session,
        tenant_id,
        normalized_name,
    )
    if has_canonical_match:
        return candidates

    seen_uuids = {candidate.uuid for candidate in candidates}
    similar = await _vector_entity_candidates(
        graph,
        embedder_client,
        tenant_id,
        query_text,
        k=k,
    )
    return candidates + [item for item in similar if item.uuid not in seen_uuids]


async def retrieve_entity_candidates(
    session: AsyncSession,
    graph: GraphSessionFactory,
    embedder_client: EmbedderClient,
    tenant_id: str,
    normalized_name: str,
    *,
    k: int = ENTITY_CANDIDATE_K,
) -> list[EntityClassifyCandidate]:
    return await _entity_candidates(
        session,
        graph,
        embedder_client,
        tenant_id,
        normalized_name,
        normalized_name,
        k=k,
    )


async def retrieve_candidates_for_changes(
    session: AsyncSession,
    graph: GraphSessionFactory,
    embedder_client: EmbedderClient,
    tenant_id: str,
    changes: list[EntityExtractChange],
    *,
    k: int = ENTITY_CANDIDATE_K,
) -> list[list[EntityClassifyCandidate]]:
    candidates_by_change: list[list[EntityClassifyCandidate]] = []
    for change in changes:
        name = (change.name or "").strip()
        candidates_by_change.append(
            await _entity_candidates(
                session,
                graph,
                embedder_client,
                tenant_id,
                normalize_entity_name(name),
                entity_embedding_text(name, change.qualifier or ""),
                k=k,
            ),
        )
    return candidates_by_change


def _build_matched_entities(
    candidates_by_change: list[list[EntityClassifyCandidate]],
) -> dict[str, CarryOverEntity | EntityClassifyCandidate]:
    matched: dict[str, CarryOverEntity | EntityClassifyCandidate] = {}
    for candidates in candidates_by_change:
        for candidate in candidates:
            matched[candidate.uuid] = candidate
    return matched


def _merge_classified_for_persist(
    extract_persist_updates: list[ClassifiedEntityChange],
    classify_batch: list[ClassifiedEntityChange],
) -> list[ClassifiedEntityChange]:
    extract_uuids = {item.uuid for item in extract_persist_updates}
    deduped_classify = [item for item in classify_batch if item.uuid not in extract_uuids]
    return extract_persist_updates + deduped_classify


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
            f"Classify batch missing item for change {changes[index].name!r} (index {index})",
        )
    return entities, warnings


async def classify_entities_from_chunk(
    *,
    session: AsyncSession,
    graph: GraphSessionFactory,
    llm_client: LLMClient,
    embedder_client: EmbedderClient,
    tenant_id: str,
    insert_changes: list[EntityExtractChange],
    resolved_extract: list[CarryOverEntity],
    extract_persist_updates: list[ClassifiedEntityChange],
    domain_vocabulary: DomainVocabulary | None = None,
    candidates_by_change: list[list[EntityClassifyCandidate]] | None = None,
) -> EntityClassifyResult:
    if not insert_changes:
        target_entities, target_warnings = build_chunk_target_entity_set(
            resolved_extract,
            [],
            matched_entities={},
        )
        return EntityClassifyResult(
            target_entities=target_entities,
            classified=extract_persist_updates,
            insert_classifications=[],
            warnings=target_warnings,
        )

    if candidates_by_change is None:
        candidates_by_change = await retrieve_candidates_for_changes(
            session,
            graph,
            embedder_client,
            tenant_id,
            insert_changes,
        )
    elif len(candidates_by_change) != len(insert_changes):
        raise ValueError(
            "candidates_by_change length must match insert_changes",
        )
    flat_candidates = [candidate for candidates in candidates_by_change for candidate in candidates]
    id_mapper = build_classify_id_mapper(
        flat_candidates,
        insert_changes,
    )
    matched_entities = _build_matched_entities(candidates_by_change)
    (
        graph_entity_types,
        entity_type_vocab_capped,
        entity_type_vocab_total,
    ) = await graph_entities.list_entity_types_for_classify_prompt(session, tenant_id)
    recommended_entity_types = (
        domain_vocabulary.recommended_entity_types
        if domain_vocabulary is not None and domain_vocabulary.has_entity_types()
        else []
    )
    entity_types = merge_recommended_vocab(recommended_entity_types, graph_entity_types)

    messages = build_entity_classify_messages(
        insert_changes,
        candidates_by_change,
        id_mapper,
        entity_types,
        entity_type_vocab_capped=entity_type_vocab_capped,
        entity_type_vocab_total=entity_type_vocab_total,
        graph_vocab_display_count=len(graph_entity_types),
    )
    response = await llm_client.complete_json(messages, EntityClassifyLLMResponse)
    aligned_entities, batch_warnings = _align_classify_response(
        response.entities,
        insert_changes,
    )
    remapped = remap_classify_llm_ids(aligned_entities, id_mapper)
    name_owners = await graph_entities.find_canonical_name_owners(
        session,
        tenant_id,
        sorted({normalize_entity_name(item.name) for item in remapped if item.name}),
    )
    classify_batch, validation_warnings = validate_entity_classify_batch(
        remapped,
        insert_changes=insert_changes,
        id_mapper=id_mapper,
        matched_entities=matched_entities,
        candidate_uuids_by_change=[
            {candidate.uuid for candidate in candidates} for candidates in candidates_by_change
        ],
        name_owners=name_owners,
    )
    classified = _merge_classified_for_persist(
        extract_persist_updates,
        classify_batch,
    )
    target_entities, target_warnings = build_chunk_target_entity_set(
        resolved_extract,
        classify_batch,
        matched_entities=matched_entities,
    )
    warnings = batch_warnings + validation_warnings + target_warnings
    return EntityClassifyResult(
        target_entities=target_entities,
        classified=classified,
        insert_classifications=classify_batch,
        warnings=warnings,
    )
