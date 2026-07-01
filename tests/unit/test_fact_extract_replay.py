import pytest
import uuid
from agentmem.models.enums import ContentType
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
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
    """Stable entity UUIDs so fact-extract replay fingerprints match fixtures."""
    counter = {"n": 0}

    def _uuid4() -> uuid.UUID:
        counter["n"] += 1
        n = counter["n"]
        return uuid.UUID(f"{n:08x}-0000-4000-8000-{n:012x}")

    monkeypatch.setattr(uuid, "uuid4", _uuid4)


@pytest.fixture
def empty_graph(monkeypatch):
    async def _no_exact_match(session, tenant_id, normalized):
        del session, tenant_id, normalized
        return None

    async def _no_vector_candidates(session, tenant_id, name, query_embedding, *, k=3):
        del session, tenant_id, name, query_embedding, k
        return []

    async def _no_entity_types(session, tenant_id):
        del session, tenant_id
        return [], False, 0

    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.graph_entities.find_entity_by_normalized_name",
        _no_exact_match,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities._vector_entity_candidates",
        _no_vector_candidates,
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
        tenant_id=f"tenant-replay-fact-{content_name}",
        changes=extract_result.changes,
        prev_chunk_entities=[],
    )
    return classify_result.target_entities


@pytest.mark.replay
async def test_extract_company_info_json_replay(replay_llm, replay_embedder, empty_graph):
    target_entities = await _target_entities(
        replay_llm,
        replay_embedder,
        "company_info.json",
        ContentType.JSON,
    )
    content = load_document("company_info.json")
    normalized = normalize_content(content, ContentType.JSON)
    result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        target_entities=target_entities,
        prev_chunk_facts=[],
    )
    assert result.changes
    assert all(change.uuid is None for change in result.changes)


@pytest.mark.replay
async def test_extract_neoncorte_about_markdown_replay(replay_llm, replay_embedder, empty_graph):
    target_entities = await _target_entities(
        replay_llm,
        replay_embedder,
        "neoncorte_about.md",
        ContentType.MARKDOWN,
    )
    content = load_document("neoncorte_about.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        target_entities=target_entities,
        prev_chunk_facts=[],
    )
    assert result.changes
    assert all(change.uuid is None for change in result.changes)


@pytest.mark.replay
async def test_extract_carry_over_unchanged_returns_empty(replay_llm):
    chunk_text = await _multi_section_chunk(replay_llm, 1)
    result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=chunk_text,
        target_entities=_MULTI_SECTION_CARRY_OVER,
        prev_chunk_facts=_MULTI_SECTION_CARRY_OVER_FACTS,
    )
    assert result.changes == []
    assert result.warnings == []


_CARRY_OVER_UPDATE_CHUNK = (
    "Revised disclosure for North America Operations: the prior statement that "
    "Acme Corp operates in North America through regional operations is updated "
    "here — Acme Corp now operates across twelve U.S. states through an expanded "
    "North America Operations network."
)


@pytest.mark.replay
async def test_extract_carry_over_update_replay(replay_llm):
    result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=_CARRY_OVER_UPDATE_CHUNK,
        target_entities=_MULTI_SECTION_CARRY_OVER,
        prev_chunk_facts=_MULTI_SECTION_CARRY_OVER_FACTS,
    )
    assert result.changes
    assert any(
        change.uuid == _MULTI_SECTION_CARRY_OVER_FACTS[0].uuid
        for change in result.changes
    )
    assert not any("Fact rejected:" in warning for warning in result.warnings)


@pytest.mark.replay
async def test_extract_multi_chunk_new_facts_replay(replay_llm, replay_embedder, empty_graph):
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
        tenant_id="tenant-replay-fact-multi-chunk-0",
        changes=extract_result.changes,
        prev_chunk_entities=[],
    )
    result = await extract_facts_from_chunk(
        llm_client=replay_llm,
        chunk_text=chunk_text,
        target_entities=classify_result.target_entities,
        prev_chunk_facts=[],
    )
    assert result.changes
    assert all(change.uuid is None for change in result.changes)
