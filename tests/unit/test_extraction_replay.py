import pytest

from agentmem.models.enums import ContentType
from agentmem.pipeline.extract import extract_from_chunk
from agentmem.pipeline.normalize import normalize_content
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.replay
async def test_extract_company_info_json_replay(replay_llm):
    content = load_document("company_info.json")
    normalized = normalize_content(content, ContentType.JSON)
    result = await extract_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        reference_time=REFERENCE_TIME,
        existing_predicates=[],
    )
    assert result.entities
    assert result.facts
    names = {entity.name for entity in result.entities}
    assert "Lignum Inc." in names


@pytest.mark.replay
async def test_extract_neoncorte_about_markdown_replay(replay_llm):
    content = load_document("neoncorte_about.md")
    normalized = normalize_content(content, ContentType.MARKDOWN)
    result = await extract_from_chunk(
        llm_client=replay_llm,
        chunk_text=normalized,
        reference_time=REFERENCE_TIME,
        existing_predicates=["WORKS_AT"],
    )
    assert result.entities
    names = {entity.name.lower() for entity in result.entities}
    assert any("neoncorte" in name for name in names)
