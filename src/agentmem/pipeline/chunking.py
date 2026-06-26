import logging
import re

from agentmem.clients.protocols import LLMClient
from agentmem.config import (
    CHUNK_H1_SPLIT_THRESHOLD,
    CHUNK_H2_SPLIT_THRESHOLD,
    CHUNK_H3_SPLIT_THRESHOLD,
    CHUNK_HR_MERGE_MAX_TOKENS,
    MAX_CHUNK_TOKENS,
)
from agentmem.pipeline.prompts.chunk_split import build_split_prompt
from dataclasses import dataclass

logger = logging.getLogger(__name__)

_H1_RE = re.compile(r"^# .+", re.MULTILINE)
_H2_RE = re.compile(r"^## .+", re.MULTILINE)
_H3_RE = re.compile(r"^### .+", re.MULTILINE)
_HEADER_LINE_RE = re.compile(r"^#{1,6} ")

_SPLIT_LEVELS: list[tuple[re.Pattern[str], int]] = [
    (_H1_RE, CHUNK_H1_SPLIT_THRESHOLD),
    (_H2_RE, CHUNK_H2_SPLIT_THRESHOLD),
    (_H3_RE, CHUNK_H3_SPLIT_THRESHOLD),
]


@dataclass(frozen=True)
class ChunkDraft:
    index: int
    chunk_total: int
    content: str


def _token_count(text: str) -> int:
    return len(text) // 4


def _has_body(text: str) -> bool:
    return any(
        line.strip() and not _HEADER_LINE_RE.match(line.strip())
        for line in text.strip().splitlines()
    )


def _split_at_level(text: str, regex: re.Pattern[str]) -> list[str]:
    matches = list(regex.finditer(text))
    if not matches:
        return [text]

    parts: list[str] = []
    pending = ""
    prev_end = 0

    for match in matches:
        if match.start() > prev_end:
            fragment = text[prev_end: match.start()]
            if _has_body(fragment):
                chunk = (pending + fragment).strip() if pending else fragment.strip()
                parts.append(chunk)
                pending = ""
            else:
                pending += fragment
        prev_end = match.start()

    last = (pending + text[prev_end:]).strip()
    if last:
        parts.append(last)

    return [part for part in parts if part.strip()]


def _greedy_merge(parts: list[str], max_tokens: int) -> list[str]:
    merged: list[str] = []
    current = ""
    for part in parts:
        candidate = (current + "\n\n" + part).strip() if current else part
        if _token_count(candidate) <= max_tokens:
            current = candidate
        else:
            if current:
                merged.append(current)
            current = part
    if current:
        merged.append(current)
    return merged


def _split_sequential(
        chunks: list[str],
        levels: list[tuple[re.Pattern[str], int]],
        max_tokens: int,
) -> list[str]:
    for regex, level_max in levels:
        new_chunks: list[str] = []
        for chunk in chunks:
            if _token_count(chunk) > level_max:
                new_chunks.extend(_split_at_level(chunk, regex))
            else:
                new_chunks.append(chunk)
        chunks = _greedy_merge(new_chunks, max_tokens)
    return _greedy_merge(chunks, max_tokens)


def _chunk_algorithmic(normalized_text: str) -> list[str]:
    text = normalized_text.strip()
    if not text:
        return []

    hr_chunks = [section.strip() for section in text.split("\n---\n") if section.strip()]
    merged = _greedy_merge(hr_chunks, CHUNK_HR_MERGE_MAX_TOKENS)
    return _split_sequential(merged, _SPLIT_LEVELS, MAX_CHUNK_TOKENS)


async def _llm_split(text: str, llm_client: LLMClient) -> list[str]:
    from agentmem.clients.protocols import ChatMessage

    prompt = build_split_prompt(text)
    try:
        raw = await llm_client.complete_text(
            [ChatMessage(role="user", content=prompt)],
        )
        chunks = [chunk.strip() for chunk in raw.split("\n---\n") if chunk.strip()]
        if chunks:
            return chunks
    except Exception:
        logger.warning("LLM chunking failed, using text as single chunk", exc_info=True)
    return [text]


async def chunk_markdown(normalized_text: str, *, llm_client: LLMClient) -> list[str]:
    text = normalized_text.strip()
    if not text:
        return []

    header_split = _chunk_algorithmic(text)

    final: list[str] = []
    for chunk in header_split:
        if _token_count(chunk) <= MAX_CHUNK_TOKENS:
            final.append(chunk)
        else:
            final.extend(await _llm_split(chunk, llm_client))

    return [chunk for chunk in final if chunk.strip()]


async def build_chunk_drafts(normalized_text: str, *, llm_client: LLMClient) -> list[ChunkDraft]:
    contents = await chunk_markdown(normalized_text, llm_client=llm_client)
    chunk_total = len(contents)
    return [
        ChunkDraft(index=index, chunk_total=chunk_total, content=content)
        for index, content in enumerate(contents)
    ]
