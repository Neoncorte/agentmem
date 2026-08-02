from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.config import FACT_CANDIDATE_K
from agentmem.graph import facts as graph_facts
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    FactClassifyCandidate,
    FactClassifyLLMItem,
    FactClassifyLLMResponse,
    FactClassifyResult,
    FactExtractChange,
)
from agentmem.models.fact import Fact
from agentmem.models.search import FactHit
from agentmem.pipeline.classify_candidates import (
    EXACT_MATCH_SIMILARITY_SCORE,
    classify_candidate_fetch_limit,
    select_classify_candidates,
)
from agentmem.pipeline.domain_vocabulary import merge_recommended_vocab
from agentmem.pipeline.normalize import compute_fact_hash
from agentmem.pipeline.prompts.fact_classify import build_fact_classify_messages
from agentmem.pipeline.short_id import (
    build_entity_id_mapper,
    build_fact_classify_id_mapper,
)
from agentmem.pipeline.target_fact_set import build_chunk_target_fact_set
from agentmem.pipeline.validate import endpoints_in_same_group
from agentmem.pipeline.validate_fact_classify import (
    remap_classify_llm_ids,
    validate_fact_classify_batch,
)
from agentmem.search.service import search as run_search
from neo4j import AsyncSession


def _fact_to_classify_candidate(
        fact: Fact,
        *,
        similarity_score: float | None = None,
) -> FactClassifyCandidate:
    return FactClassifyCandidate(
        uuid=fact.uuid,
        fact=fact.fact,
        predicate=fact.predicate,
        source_uuid=fact.source_entity_uuid,
        target_uuid=fact.target_entity_uuid,
        similarity_score=similarity_score,
    )


def _fact_hit_to_classify_candidate(hit: FactHit) -> FactClassifyCandidate:
    if hit.vector_score is None:
        raise ValueError(f"Fact classify candidate {hit.fact_uuid!r} missing vector_score")
    return FactClassifyCandidate(
        uuid=hit.fact_uuid,
        fact=hit.fact,
        predicate=hit.predicate,
        source_uuid=hit.source_entity.uuid,
        target_uuid=hit.target_entity.uuid,
        similarity_score=hit.vector_score,
    )


async def _vector_fact_candidates(
        graph: GraphSessionFactory,
        embedder_client: EmbedderClient,
        tenant_id: str,
        fact_text: str,
        *,
        source_uuid: str,
        target_uuid: str,
        k: int = FACT_CANDIDATE_K,
) -> list[FactClassifyCandidate]:
    results = await run_search(
        graph,
        embedder_client,
        fact_text,
        tenant_id=tenant_id,
        search_scope=["facts"],
        limit=classify_candidate_fetch_limit(k),
        graph_hop_seed_k=0,
        materialize_chunk_hits=False,
    )
    hits = results.facts
    filtered = [
        hit
        for hit in hits
        if hit.vector_score is not None
           and endpoints_in_same_group(
            hit.source_entity.uuid,
            hit.target_entity.uuid,
            source_uuid,
            target_uuid,
        )
    ]
    selected = select_classify_candidates(
        filtered,
        score_fn=lambda hit: hit.score,
        k=k,
    )
    return [_fact_hit_to_classify_candidate(hit) for hit in selected]


async def retrieve_candidates_for_changes(
        session: AsyncSession,
        graph: GraphSessionFactory,
        embedder_client: EmbedderClient,
        tenant_id: str,
        changes: list[FactExtractChange],
        *,
        k: int = FACT_CANDIDATE_K,
) -> list[list[FactClassifyCandidate]]:
    if not changes:
        return []

    candidates_by_change: list[list[FactClassifyCandidate] | None] = [None] * len(changes)
    embed_queue: list[tuple[int, str]] = []

    for index, change in enumerate(changes):
        fact_hash = compute_fact_hash(change.fact)
        exact_match = await graph_facts.find_fact_by_hash_in_group(
            session,
            tenant_id,
            change.source_uuid,
            change.target_uuid,
            fact_hash,
        )
        if exact_match is None and change.source_uuid != change.target_uuid:
            exact_match = await graph_facts.find_fact_by_hash_in_group(
                session,
                tenant_id,
                change.target_uuid,
                change.source_uuid,
                fact_hash,
            )
        if exact_match is not None:
            candidates_by_change[index] = [
                _fact_to_classify_candidate(
                    exact_match,
                    similarity_score=EXACT_MATCH_SIMILARITY_SCORE,
                ),
            ]
        else:
            embed_queue.append((index, change.fact.strip()))

    for index, fact_text in embed_queue:
        change = changes[index]
        candidates_by_change[index] = await _vector_fact_candidates(
            graph,
            embedder_client,
            tenant_id,
            fact_text,
            source_uuid=change.source_uuid,
            target_uuid=change.target_uuid,
            k=k,
        )

    return [candidates or [] for candidates in candidates_by_change]


def _build_matched_facts(
        prev_chunk_facts: list[CarryOverFact],
        candidates_by_change: list[list[FactClassifyCandidate]],
) -> dict[str, CarryOverFact | FactClassifyCandidate]:
    matched: dict[str, CarryOverFact | FactClassifyCandidate] = {}
    for fact in prev_chunk_facts:
        matched[fact.uuid] = fact
    for candidates in candidates_by_change:
        for candidate in candidates:
            matched[candidate.uuid] = candidate
    return matched


def _build_known_hashes_in_group(
        prev_chunk_facts: list[CarryOverFact],
        candidates_by_change: list[list[FactClassifyCandidate]],
) -> dict[tuple[str, str, str], str]:
    known: dict[tuple[str, str, str], str] = {}

    def _register(
            source_uuid: str,
            target_uuid: str,
            fact_text: str,
            fact_uuid: str,
    ) -> None:
        fact_hash = compute_fact_hash(fact_text)
        known[(source_uuid, target_uuid, fact_hash)] = fact_uuid
        if source_uuid != target_uuid:
            known[(target_uuid, source_uuid, fact_hash)] = fact_uuid

    for fact in prev_chunk_facts:
        _register(fact.source_uuid, fact.target_uuid, fact.fact, fact.uuid)
    for candidates in candidates_by_change:
        for candidate in candidates:
            _register(
                candidate.source_uuid,
                candidate.target_uuid,
                candidate.fact,
                candidate.uuid,
            )

    return known


def _align_classify_response(
        facts: list[FactClassifyLLMItem],
        changes: list[FactExtractChange],
) -> tuple[list[FactClassifyLLMItem], list[str]]:
    warnings: list[str] = []
    expected = len(changes)
    actual = len(facts)
    if actual == expected:
        return facts, warnings

    warnings.append(
        f"Fact classify batch size mismatch: expected {expected} items, got {actual}",
    )
    if actual > expected:
        surplus = actual - expected
        warnings.append(f"Fact classify batch rejected {surplus} surplus item(s)")
        return facts[:expected], warnings

    for index in range(actual, expected):
        warnings.append(
            f"Fact classify batch missing item for change {changes[index].fact!r} "
            f"(index {index})",
        )
    return facts, warnings


async def classify_facts_from_chunk(
        *,
        session: AsyncSession,
        graph: GraphSessionFactory,
        llm_client: LLMClient,
        embedder_client: EmbedderClient,
        tenant_id: str,
        changes: list[FactExtractChange],
        prev_chunk_facts: list[CarryOverFact],
        target_entities: list[CarryOverEntity],
        domain_vocabulary: DomainVocabulary | None = None,
        candidates_by_change: list[list[FactClassifyCandidate]] | None = None,
) -> FactClassifyResult:
    if not changes:
        return FactClassifyResult(
            target_facts=list(prev_chunk_facts),
            classified=[],
        )

    if candidates_by_change is None:
        candidates_by_change = await retrieve_candidates_for_changes(
            session,
            graph,
            embedder_client,
            tenant_id,
            changes,
        )
    elif len(candidates_by_change) != len(changes):
        raise ValueError(
            "candidates_by_change length must match changes",
        )
    flat_candidates = [
        candidate
        for candidates in candidates_by_change
        for candidate in candidates
    ]
    id_mapper = build_fact_classify_id_mapper(
        flat_candidates,
        prev_chunk_facts,
        changes,
    )
    entity_id_mapper = build_entity_id_mapper(target_entities)
    matched_facts = _build_matched_facts(prev_chunk_facts, candidates_by_change)
    known_hashes_in_group = _build_known_hashes_in_group(
        prev_chunk_facts,
        candidates_by_change,
    )
    target_entity_uuids = {entity.uuid for entity in target_entities}
    graph_predicates, predicate_vocab_capped, predicate_vocab_total = (
        await graph_facts.list_predicates_for_classify_prompt(session, tenant_id)
    )
    recommended_predicates = (
        domain_vocabulary.recommended_predicates
        if domain_vocabulary is not None and domain_vocabulary.has_predicates()
        else []
    )
    predicates = merge_recommended_vocab(recommended_predicates, graph_predicates)

    messages = build_fact_classify_messages(
        changes,
        candidates_by_change,
        id_mapper,
        entity_id_mapper,
        predicates,
        predicate_vocab_capped=predicate_vocab_capped,
        predicate_vocab_total=predicate_vocab_total,
        graph_vocab_display_count=len(graph_predicates),
    )
    response = await llm_client.complete_json(messages, FactClassifyLLMResponse)
    aligned_facts, batch_warnings = _align_classify_response(response.facts, changes)
    remapped = remap_classify_llm_ids(aligned_facts, id_mapper)
    classified, validation_warnings = validate_fact_classify_batch(
        remapped,
        changes=changes,
        id_mapper=id_mapper,
        matched_facts=matched_facts,
        known_hashes_in_group=known_hashes_in_group,
        target_entity_uuids=target_entity_uuids,
    )
    warnings = batch_warnings + validation_warnings
    target_facts = build_chunk_target_fact_set(
        prev_chunk_facts,
        changes,
        classified,
        matched_facts=matched_facts,
    )
    return FactClassifyResult(
        target_facts=target_facts,
        classified=classified,
        warnings=warnings,
    )
