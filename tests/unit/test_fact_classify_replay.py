import pytest
import uuid

from agentmem.models.enums import ContentType
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
from agentmem.pipeline.classify_facts import classify_facts_from_chunk
from agentmem.pipeline.extract_entities import extract_entities_from_chunk
from agentmem.pipeline.extract_facts import extract_facts_from_chunk
from agentmem.pipeline.normalize import normalize_content
from tests.helpers import load_document

_MULTI_SECTION_CARRY_OVER = [
    CarryOverEntity(
        uuid="00000004-0000-4000-8000-000000000004",
        name="Acme Corp",
        summary=(
            "Acme Corp operates in multiple regions and product lines, "
            "including North America."
        ),
    ),
    CarryOverEntity(
        uuid="00000005-0000-4000-8000-000000000005",
        name="North America Operations",
        summary="North America Operations is a region covered in the Acme Corp annual report.",
    ),
    CarryOverEntity(
        uuid="00000006-0000-4000-8000-000000000006",
        name="Acme Corp Annual Report",
        summary=(
            "The Acme Corp Annual Report documents operations in regions like North America."
        ),
    ),
]

_MULTI_SECTION_CARRY_OVER_FACTS = [
    CarryOverFact(
        uuid="00000007-0000-4000-8000-000000000007",
        fact="Acme Corp operates in North America through regional operations.",
        predicate="OPERATES_IN",
        source_uuid="00000004-0000-4000-8000-000000000004",
        target_uuid="00000005-0000-4000-8000-000000000005",
    ),
]


@pytest.fixture(autouse=True)
def deterministic_uuids(monkeypatch):
    counter = {"n": 0}

    def _uuid4() -> uuid.UUID:
        counter["n"] += 1
        n = counter["n"]
        return uuid.UUID(f"{n:08x}-0000-4000-8000-{n:012x}")

    monkeypatch.setattr(uuid, "uuid4", _uuid4)


@pytest.fixture
def empty_graph(monkeypatch):
    async def _no_exact_match(session, tenant_id, source_uuid, target_uuid, fact_hash):
        del session, tenant_id, source_uuid, target_uuid, fact_hash
        return None

    async def _no_vector_candidates(
            session,
            tenant_id,
            query_embedding,
            *,
            source_uuid,
            target_uuid,
            k=3,
    ):
        del session, tenant_id, query_embedding, source_uuid, target_uuid, k
        return []

    async def _no_predicates(session, tenant_id):
        del session, tenant_id
        return [], False, 0

    async def _no_entity_exact_match(session, tenant_id, normalized):
        del session, tenant_id, normalized
        return None

    async def _no_entity_vector_candidates(session, tenant_id, name, query_embedding, *, k=3):
        del session, tenant_id, name, query_embedding, k
        return []

    async def _no_entity_types(session, tenant_id):
        del session, tenant_id
        return [], False, 0

    monkeypatch.setattr(
        "agentmem.pipeline.classify_facts.graph_facts.find_fact_by_hash_in_group",
        _no_exact_match,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_facts._vector_fact_candidates",
        _no_vector_candidates,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_facts.graph_facts.list_predicates_for_classify_prompt",
        _no_predicates,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.graph_entities.find_entity_by_normalized_name",
        _no_entity_exact_match,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities._vector_entity_candidates",
        _no_entity_vector_candidates,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.graph_entities.list_entity_types_for_classify_prompt",
        _no_entity_types,
    )


async def _multi_section_chunk(replay_llm, index: int) -> str:
    content = load_document("multi_section_long.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    drafts = await build_chunk_drafts(normalized, llm_client=replay_llm)
    return drafts[index].content


async def _target_entities(replay_llm, replay_embedder, content_name: str, content_type: ContentType):
    content = load_document(content_name)
    normalized = normalize_content(content, content_type)
    extract_result = await extract_entities_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        prev_chunk_entities=[],
    )
    classify_result = await classify_entities_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id=f"tenant-replay-fact-classify-{content_name}",
        changes=extract_result.changes,
        prev_chunk_entities=[],
    )
    return classify_result.target_entities


async def test_classify_empty_changes_is_noop():
    prev = [
        CarryOverFact(
            uuid="00000001-0000-4000-8000-000000000001",
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    result = await classify_facts_from_chunk(
        session=None,
        llm_client=None,
        embedder_client=None,
        tenant_id="tenant-test",
        changes=[],
        prev_chunk_facts=prev,
        target_entities=[],
    )
    assert result.target_facts == prev
    assert result.classified == []
    assert result.warnings == []


@pytest.mark.replay
async def test_classify_company_info_json_replay(replay_llm, replay_embedder, empty_graph):
    target_entities = await _target_entities(
        replay_llm,
        replay_embedder,
        "company_info.json",
        ContentType.JSON,
    )
    content = load_document("company_info.json")
    normalized = normalize_content(content, ContentType.JSON)
    extract_result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        target_entities=target_entities,
        prev_chunk_facts=[],
    )
    assert extract_result.changes

    result = await classify_facts_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id="tenant-replay-fact-classify-company-info",
        changes=extract_result.changes,
        prev_chunk_facts=[],
        target_entities=target_entities,
    )

    assert len(result.classified) == len(extract_result.changes)
    assert len(result.target_facts) == len(extract_result.changes)
    assert all(item.action == "insert" for item in result.classified)
    assert not result.warnings


@pytest.mark.replay
async def test_classify_neoncorte_about_markdown_replay(replay_llm, replay_embedder, empty_graph):
    target_entities = await _target_entities(
        replay_llm,
        replay_embedder,
        "neoncorte_about.md",
        ContentType.MARKDOWN,
    )
    content = load_document("neoncorte_about.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    extract_result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        target_entities=target_entities,
        prev_chunk_facts=[],
    )
    assert extract_result.changes

    result = await classify_facts_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id="tenant-replay-fact-classify-neoncorte",
        changes=extract_result.changes,
        prev_chunk_facts=[],
        target_entities=target_entities,
    )

    assert len(result.classified) == len(extract_result.changes)
    assert len(result.target_facts) == len(extract_result.changes)
    assert not result.warnings


@pytest.mark.replay
async def test_classify_carry_through_plus_insert_replay(
        replay_llm,
        replay_embedder,
        empty_graph,
):
    chunk_text = await _multi_section_chunk(replay_llm, 0)
    extract_result = await extract_entities_from_chunk(
        llm_client=replay_llm,
        chunk_text=chunk_text,
        prev_chunk_entities=[],
    )
    classify_result = await classify_entities_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id="tenant-replay-fact-classify-multi-chunk-0",
        changes=extract_result.changes,
        prev_chunk_entities=[],
    )
    fact_extract_result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=chunk_text,
        target_entities=classify_result.target_entities,
        prev_chunk_facts=[],
    )
    assert fact_extract_result.changes

    result = await classify_facts_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id="tenant-replay-fact-classify-multi-chunk-0",
        changes=fact_extract_result.changes,
        prev_chunk_facts=[],
        target_entities=classify_result.target_entities,
    )

    assert len(result.target_facts) == len(fact_extract_result.changes)
    assert len(result.classified) == len(fact_extract_result.changes)
    assert all(item.action == "insert" for item in result.classified)
    assert not result.warnings


@pytest.mark.replay
async def test_classify_empty_step5_changes_returns_carry_over(replay_llm, replay_embedder, empty_graph):
    chunk_text = await _multi_section_chunk(replay_llm, 1)
    fact_extract_result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=chunk_text,
        target_entities=_MULTI_SECTION_CARRY_OVER,
        prev_chunk_facts=_MULTI_SECTION_CARRY_OVER_FACTS,
    )
    assert fact_extract_result.changes == []

    result = await classify_facts_from_chunk(
        session=None,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id="tenant-replay-fact-classify-carry-through",
        changes=fact_extract_result.changes,
        prev_chunk_facts=_MULTI_SECTION_CARRY_OVER_FACTS,
        target_entities=_MULTI_SECTION_CARRY_OVER,
    )

    assert result.target_facts == _MULTI_SECTION_CARRY_OVER_FACTS
    assert result.classified == []
    assert result.warnings == []
