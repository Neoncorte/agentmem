import importlib

import pytest

from agentmem.models.enums import ContentType
from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.chunking import build_chunk_drafts
from agentmem.pipeline.normalize import normalize_content
from tests.helpers import (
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


async def _multi_section_chunk(replay_llm, index: int) -> str:
    content = load_document("multi_section_long.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    drafts = await build_chunk_drafts(normalized, llm_client=replay_llm)
    return drafts[index].content


@pytest.mark.replay
async def test_extract_company_info_json_replay(replay_llm, replay_embedder):
    content = load_document("company_info.json")
    normalized = normalize_content(content, ContentType.JSON)
    result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=normalized,
    )
    assert result.changes
    names = {change.name for change in result.changes if change.action == "insert"}
    assert "Dr. Oh-Jin Park" in names
    assert "3PLINK International" in names
    assert all(change.action == "insert" for change in result.changes)


@pytest.mark.replay
async def test_extract_neoncorte_about_markdown_replay(replay_llm, replay_embedder):
    content = load_document("neoncorte_about.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=normalized,
    )
    assert result.changes
    names = {change.name.lower() for change in result.changes if change.action == "insert"}
    assert any("neoncorte" in name for name in names)
    assert all(change.action == "insert" for change in result.changes)


@pytest.mark.replay
async def test_extract_multi_chunk_new_entity_european_expansion(replay_llm, replay_embedder):
    result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=_EUROPEAN_EXPANSION_CHUNK,
        prev_chunk_entities=_MULTI_SECTION_CARRY_OVER,
    )
    assert result.changes
    inserts = [change for change in result.changes if change.action == "insert"]
    assert len(inserts) == 1
    assert inserts[0].name == "European Expansion"
    assert any(change.action == "unchanged" for change in result.changes)
    assert not result.warnings


@pytest.mark.replay
async def test_extract_multi_chunk_unchanged_only_no_inserts(replay_llm, replay_embedder):
    chunk_text = await _multi_section_chunk(replay_llm, 3)
    result = await extract_entities_replay(
        replay_llm=replay_llm,
        replay_embedder=replay_embedder,
        chunk_text=chunk_text,
        prev_chunk_entities=_MULTI_SECTION_CARRY_OVER,
    )
    inserts = [change for change in result.changes if change.action == "insert"]
    assert not inserts
    assert all(change.action in {"unchanged", "update"} for change in result.changes)
    assert not result.warnings


def test_combined_extract_module_removed():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("agentmem.pipeline.extract")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("agentmem.pipeline.prompts.extraction")
