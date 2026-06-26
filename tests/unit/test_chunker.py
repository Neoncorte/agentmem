"""Tests for default markdown chunker."""
import pytest
from agentmem.clients.protocols import ChatMessage
from agentmem.pipeline.chunking import (
    _H1_RE,
    _H2_RE,
    _H3_RE,
    _SPLIT_LEVELS,
    _greedy_merge,
    _split_at_level,
    _split_sequential,
    _token_count,
    build_chunk_drafts,
    chunk_markdown,
)
from dataclasses import (
    dataclass,
    field,
)
from unittest.mock import AsyncMock


@dataclass
class MockLLMClient:
    model: str = "test-model"
    small_llm_model: str = "test-small-model"
    text_response: str = ""
    text_side_effect: Exception | None = None
    complete_text_calls: list[list[ChatMessage]] = field(default_factory=list)

    async def complete_json(self, messages, response_model, *, max_tokens=None):
        raise NotImplementedError

    async def complete_text(self, messages, *, max_tokens=None):
        self.complete_text_calls.append(messages)
        if self.text_side_effect is not None:
            raise self.text_side_effect
        return self.text_response


class TestTokenCount:
    def test_empty_string(self):
        assert _token_count("") == 0

    def test_approximation(self):
        text = "a" * 400
        assert _token_count(text) == 100

    def test_longer_text(self):
        text = "word " * 1000
        assert _token_count(text) == 1250


class TestSplitAtLevel:
    def test_no_headers(self):
        text = "Just some plain text."
        result = _split_at_level(text, _H1_RE)
        assert result == [text]

    def test_single_h1_no_preceding_body(self):
        text = "# Header\n\nContent here."
        result = _split_at_level(text, _H1_RE)
        assert len(result) == 1
        assert "# Header" in result[0]

    def test_two_h2_sections(self):
        text = "# Section 1\n\nContent 1.\n\n## Section 2\n\nContent 2."
        result = _split_at_level(text, _H2_RE)
        assert len(result) == 2
        assert "# Section 1" in result[0]
        assert "## Section 2" in result[1]

    def test_h1_does_not_split_at_h2(self):
        text = "# Section 1\n\nContent 1.\n\n## Section 2\n\nContent 2."
        result = _split_at_level(text, _H1_RE)
        assert len(result) == 1

    def test_h4_not_split(self):
        text = "Intro text.\n\n### H3 header\n\nContent\n\n#### H4 deeper\n\nMore content"
        result = _split_at_level(text, _H3_RE)
        assert len(result) == 2
        assert "#### H4 deeper" in result[1]

    def test_leading_text_before_first_header(self):
        text = "Intro paragraph.\n\n## Section\n\nBody."
        result = _split_at_level(text, _H2_RE)
        assert len(result) == 2
        assert "Intro paragraph" in result[0]
        assert "## Section" in result[1]

    def test_consecutive_headers_stay_together(self):
        text = "## Section\n\nContent.\n\n### Sub\n\n### Sub2\n\nBody."
        result = _split_at_level(text, _H3_RE)
        assert len(result) == 2
        assert "## Section" in result[0]
        assert "### Sub" in result[1]
        assert "### Sub2" in result[1]

    def test_empty_parts_filtered(self):
        text = "## H1\n\n## H2\n\nContent"
        result = _split_at_level(text, _H2_RE)
        assert len(result) == 1
        assert all(part.strip() for part in result)


class TestGreedyMerge:
    def test_single_part_below_limit(self):
        result = _greedy_merge(["short text"], 100)
        assert result == ["short text"]

    def test_merges_small_parts(self):
        parts = ["aaa", "bbb", "ccc"]
        result = _greedy_merge(parts, 1000)
        assert len(result) == 1

    def test_splits_when_limit_exceeded(self):
        big = "x" * 2000
        parts = [big, big, big]
        result = _greedy_merge(parts, 600)
        assert len(result) == 3

    def test_partial_merge(self):
        small = "a" * 100
        big = "b" * 2000
        parts = [small, small, big]
        result = _greedy_merge(parts, 500)
        assert len(result) == 2


class TestSplitSequential:
    def test_empty_levels_just_merges(self):
        result = _split_sequential(["tiny a", "tiny b", "tiny c"], [], 1000)
        assert len(result) == 1

    def test_small_chunks_merged_across_all_levels(self):
        result = _split_sequential(["small one", "small two", "small three"], _SPLIT_LEVELS, 1000)
        assert len(result) == 1

    def test_h2_splits_when_h1_cannot(self):
        content = "word " * 300
        text = f"# Chapter\n\nIntro.\n\n## Section A\n\n{content}\n\n## Section B\n\n{content}"
        result = _split_sequential([text], _SPLIT_LEVELS, 400)
        assert len(result) >= 2

    def test_no_headers_leaves_chunk_intact(self):
        big = "word " * 1000
        result = _split_sequential([big], _SPLIT_LEVELS, 600)
        assert len(result) == 1
        assert result[0] == big


class TestChunkMarkdown:
    @pytest.mark.asyncio
    async def test_empty_text_returns_empty(self):
        llm = MockLLMClient()
        result = await chunk_markdown("", llm_client=llm)
        assert result == []

    @pytest.mark.asyncio
    async def test_whitespace_only_returns_empty(self):
        llm = MockLLMClient()
        result = await chunk_markdown("   \n\n  ", llm_client=llm)
        assert result == []

    @pytest.mark.asyncio
    async def test_short_text_single_chunk(self):
        llm = MockLLMClient()
        text = "# Report\n\nThis is a short report."
        result = await chunk_markdown(text, llm_client=llm)
        assert len(result) == 1
        assert result[0] == text

    @pytest.mark.asyncio
    async def test_splits_on_horizontal_rule(self):
        llm = MockLLMClient()
        big_content = "word " * 750
        section1 = f"# Part 1\n\n{big_content}"
        section2 = f"# Part 2\n\n{big_content}"
        text = f"{section1}\n---\n{section2}"
        result = await chunk_markdown(text, llm_client=llm)
        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_small_segments_merged_across_horizontal_rules(self):
        llm = MockLLMClient()
        text = "Short intro.\n---\nShort middle.\n---\nShort end."
        result = await chunk_markdown(text, llm_client=llm)
        assert len(result) == 1

    @pytest.mark.asyncio
    async def test_splits_on_headers_when_oversized(self):
        llm = MockLLMClient()
        section_content = "word " * 600
        text = f"# Section A\n\n{section_content}\n\n## Section B\n\n{section_content}"
        result = await chunk_markdown(text, llm_client=llm)
        assert len(result) >= 2

    @pytest.mark.asyncio
    async def test_llm_fallback_called_for_oversized_chunk(self):
        llm = MockLLMClient(
            text_response="chunk one\n---\nchunk two\n---\nchunk three",
        )
        big_text = "word " * 10000
        result = await chunk_markdown(big_text, llm_client=llm)
        assert len(llm.complete_text_calls) == 1
        assert result == ["chunk one", "chunk two", "chunk three"]

    @pytest.mark.asyncio
    async def test_llm_fallback_no_separator_returns_single_chunk(self):
        llm = MockLLMClient(text_response="some response without any separator")
        big_text = "word " * 10000
        result = await chunk_markdown(big_text, llm_client=llm)
        assert len(result) == 1
        assert result[0] == "some response without any separator"

    @pytest.mark.asyncio
    async def test_llm_fallback_exception_returns_whole_chunk(self):
        llm = MockLLMClient(text_side_effect=RuntimeError("LLM unreachable"))
        big_text = "word " * 10000
        result = await chunk_markdown(big_text, llm_client=llm)
        assert len(result) == 1
        assert result[0] == big_text.strip()

    @pytest.mark.asyncio
    async def test_llm_not_called_for_small_text(self):
        llm = MockLLMClient()
        text = "# Small document\n\nJust a few words."
        await chunk_markdown(text, llm_client=llm)
        assert llm.complete_text_calls == []

    @pytest.mark.asyncio
    async def test_output_chunks_are_non_empty(self):
        llm = MockLLMClient()
        text = "# A\n\nContent A.\n\n---\n\n# B\n\nContent B."
        result = await chunk_markdown(text, llm_client=llm)
        assert all(chunk.strip() for chunk in result)


class TestBuildChunkDrafts:
    @pytest.mark.asyncio
    async def test_drafts_have_contiguous_indices_and_shared_total(self):
        llm = MockLLMClient()
        section_content = "word " * 600
        text = f"# Section A\n\n{section_content}\n\n## Section B\n\n{section_content}"
        drafts = await build_chunk_drafts(text, llm_client=llm)
        assert len(drafts) >= 2
        chunk_total = drafts[0].chunk_total
        assert chunk_total == len(drafts)
        assert [draft.index for draft in drafts] == list(range(chunk_total))
        assert all(draft.chunk_total == chunk_total for draft in drafts)
