"""Unit tests for ChunkDraft invariants."""

import pytest

from agentmem.pipeline.chunking import (
    ChunkDraft,
    build_chunk_drafts,
)


class MockLLMClient:
    model = "test-model"
    small_llm_model = "test-small-model"

    async def complete_json(self, messages, response_model, *, max_tokens=None):
        raise NotImplementedError

    async def complete_text(self, messages, *, max_tokens=None):
        return ""


@pytest.mark.asyncio
async def test_single_chunk_draft_defaults():
    llm = MockLLMClient()
    drafts = await build_chunk_drafts("# Title\n\nShort body.", llm_client=llm)
    assert drafts == [
        ChunkDraft(
            index=0,
            chunk_total=1,
            content="# Title\n\nShort body.",
            section_path="Title",
        ),
    ]


@pytest.mark.asyncio
async def test_multi_chunk_indices_are_zero_based_without_gaps():
    llm = MockLLMClient()
    section = "word " * 600
    text = f"# Alpha\n\n{section}\n\n## Beta\n\n{section}\n\n## Gamma\n\n{section}"
    drafts = await build_chunk_drafts(text, llm_client=llm)
    indices = [draft.index for draft in drafts]
    assert indices == list(range(len(drafts)))
    assert all(draft.chunk_total == len(drafts) for draft in drafts)
