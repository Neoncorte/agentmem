import json
from unittest.mock import AsyncMock

import pytest
from tests.helpers import (
    MULTI_SECTION_CARRY_OVER_ENTITIES,
    classify_entities_replay,
    extract_entities_replay,
    load_document,
)

from agentmem.models.enums import ContentType
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
from agentmem.pipeline.normalize import normalize_content
from agentmem.pipeline.prompts.entity_classify import build_entity_classify_messages
from agentmem.pipeline.short_id import build_classify_id_mapper

_EUROPEAN_EXPANSION_CHUNK = (
    "## European Expansion\n\n"
    "European Expansion is a distinct business domain at Acme Corp, separate from "
    "North America Operations. The Acme Corp Annual Report includes a dedicated "
    "European Expansion section describing regional operations."
)


@pytest.fixture
def empty_graph(monkeypatch):
    """First-chunk classify: graph empty before persist (matches ingest order)."""

    async def _no_exact_match(session, tenant_id, normalized, *, limit):
        del session, tenant_id, normalized, limit
        return []

    async def _no_name_owners(session, tenant_id, normalized_names):
        del session, tenant_id, normalized_names
        return {}

    async def _no_vector_candidates(graph, embedder_client, tenant_id, name, *, k=3):
        del graph, embedder_client, tenant_id, name, k
        return []

    async def _no_entity_types(session, tenant_id):
        del session, tenant_id
        return [], False, 0

    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.graph_entities.find_entities_by_normalized_name",
        _no_exact_match,
    )
    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.graph_entities.find_canonical_name_owners",
        _no_name_owners,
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
            qualifier="Qualifier.",
            summary="Summary.",
        ),
    ]
    result = await classify_entities_from_chunk(
        session=None,
        graph=AsyncMock(),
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


def test_entity_classify_prompt_adds_note_when_candidate_name_matches_change():
    changes = [
        EntityExtractChange(action="insert", name="  Acme Corp  ", qualifier="New company."),
    ]
    candidates = [
        EntityClassifyCandidate(
            uuid="00000001-0000-4000-8000-000000000001",
            name="acme corp",
            qualifier="Existing company.",
            summary="Summary.",
        ),
        EntityClassifyCandidate(
            uuid="00000002-0000-4000-8000-000000000002",
            name="Acme Corporation",
            qualifier="Similar name.",
            summary="Summary.",
        ),
    ]
    id_mapper = build_classify_id_mapper(candidates, changes)
    messages = build_entity_classify_messages(
        changes,
        [candidates],
        id_mapper,
        entity_types=[],
    )
    payload = json.loads(
        messages[1]
        .content.split("Entity changes to classify:\n", maxsplit=1)[1]
        .split("\n\n", maxsplit=1)[0],
    )
    assert "note" in payload[0]["candidates"][0]
    assert "merge if they are the same entity" in payload[0]["candidates"][0]["note"]
    assert "note" not in payload[0]["candidates"][1]


def test_entity_classify_prompt_omits_summary_from_candidates():
    changes = [
        EntityExtractChange(action="insert", name="Acme Corp", qualifier="New company."),
    ]
    candidates = [
        EntityClassifyCandidate(
            uuid="00000001-0000-4000-8000-000000000001",
            name="Acme Corp",
            qualifier="Existing company.",
            summary="In-memory summary must not leak to prompt.",
        ),
    ]
    id_mapper = build_classify_id_mapper(candidates, changes)
    messages = build_entity_classify_messages(
        changes,
        [candidates],
        id_mapper,
        entity_types=[],
    )
    payload = json.loads(
        messages[1]
        .content.split("Entity changes to classify:\n", maxsplit=1)[1]
        .split("\n\n", maxsplit=1)[0],
    )
    assert payload[0]["qualifier"] == "New company."
    assert payload[0]["candidates"][0]["qualifier"] == "Existing company."
    assert "summary" not in payload[0]
    assert "summary" not in payload[0]["candidates"][0]
    assert "In-memory summary must not leak to prompt." not in messages[1].content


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
    assert all(entity.qualifier for entity in result.target_entities)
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
        prev_chunk_entities=MULTI_SECTION_CARRY_OVER_ENTITIES,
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
        prev_chunk_entities=MULTI_SECTION_CARRY_OVER_ENTITIES,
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
