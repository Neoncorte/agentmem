import pytest

from agentmem.models.enums import ContentType
from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
from agentmem.pipeline.normalize import normalize_content
from tests.helpers import (
    classify_entities_replay,
    extract_entities_replay,
    load_document,
)

# Carry-over after chunk 0 of multi_section_long.md (integration UUID sequence).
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

_EUROPEAN_EXPANSION_CHUNK = (
    "## European Expansion\n\n"
    "European Expansion is a distinct business domain at Acme Corp, separate from "
    "North America Operations. The Acme Corp Annual Report includes a dedicated "
    "European Expansion section describing regional operations."
)


@pytest.fixture
def empty_graph(monkeypatch):
    """First-chunk classify: graph empty before persist (matches ingest order)."""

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


async def test_classify_empty_insert_changes_is_noop():
    resolved = [
        CarryOverEntity(
            uuid="00000001-0000-4000-8000-000000000001",
            name="Acme Corp",
            summary="Summary.",
        ),
    ]
    result = await classify_entities_from_chunk(
        session=None,
        llm_client=None,
        embedder_client=None,
        tenant_id="tenant-test",
        insert_changes=[],
        resolved_extract=resolved,
        extract_persist_updates=[],
    )
    assert result.target_entities == resolved
    assert result.classified == []
    assert result.warnings == []


@pytest.mark.replay
async def test_classify_company_info_json_replay(replay_llm, replay_embedder, empty_graph):
    content = load_document("company_info.json")
    normalized = normalize_content(content, ContentType.JSON)
    extract_result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=normalized,
        tenant_id="tenant-replay-company-info",
    )
    assert extract_result.changes
    insert_changes = [c for c in extract_result.changes if c.action == "insert"]
    assert insert_changes

    result = await classify_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        extract_result=extract_result,
        tenant_id="tenant-replay-company-info",
    )

    assert len(result.classified) == len(insert_changes)
    assert len(result.target_entities) == len(extract_result.changes)
    assert all(item.action == "insert" for item in result.classified)
    assert "Dr. Oh-Jin Park" in {entity.name for entity in result.target_entities}
    assert not result.warnings


@pytest.mark.replay
async def test_classify_neoncorte_about_markdown_replay(replay_llm, replay_embedder, empty_graph):
    content = load_document("neoncorte_about.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    extract_result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=normalized,
        tenant_id="tenant-replay-neoncorte",
    )
    assert extract_result.changes
    insert_changes = [c for c in extract_result.changes if c.action == "insert"]
    assert insert_changes

    result = await classify_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        extract_result=extract_result,
        tenant_id="tenant-replay-neoncorte",
    )

    assert len(result.classified) == len(insert_changes)
    assert len(result.target_entities) == len(extract_result.changes)
    names = {entity.name.lower() for entity in result.target_entities}
    assert any("neoncorte" in name for name in names)
    assert not result.warnings


@pytest.mark.replay
async def test_classify_chunk_scoped_drop_unmentioned_carry_over(
        replay_llm,
        replay_embedder,
        empty_graph,
):
    """Chunk 1 of multi_section_long: North America Ops not mentioned → dropped from target set."""
    chunk_text = await _multi_section_chunk(replay_llm, 1)
    extract_result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=chunk_text,
        prev_chunk_entities=_MULTI_SECTION_CARRY_OVER,
        tenant_id="tenant-replay-multi-chunk-drop",
    )

    result = await classify_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        extract_result=extract_result,
        tenant_id="tenant-replay-multi-chunk-drop",
    )

    target_names = {entity.name for entity in result.target_entities}
    assert "North America Operations" not in target_names
    assert not any(
        change.action == "insert" and change.name == "North America Operations"
        for change in extract_result.changes
    )


@pytest.mark.replay
async def test_classify_chunk_scoped_unchanged_plus_insert_replay(
        replay_llm,
        replay_embedder,
        empty_graph,
):
    chunk_text = _EUROPEAN_EXPANSION_CHUNK
    extract_result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=chunk_text,
        prev_chunk_entities=_MULTI_SECTION_CARRY_OVER,
        tenant_id="tenant-replay-multi-chunk",
    )
    assert extract_result.changes
    insert_changes = [c for c in extract_result.changes if c.action == "insert"]
    assert any(change.name == "European Expansion" for change in insert_changes)

    result = await classify_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        extract_result=extract_result,
        tenant_id="tenant-replay-multi-chunk",
    )

    target_names = {entity.name for entity in result.target_entities}
    assert "Acme Corp" in target_names
    assert "North America Operations" in target_names
    assert "European Expansion" in target_names
    assert any(item.action == "insert" for item in result.classified)
    assert not result.warnings
