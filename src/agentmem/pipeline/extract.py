from agentmem.clients.protocols import ChatMessage
from agentmem.config import EXTRACTION_MAX_TOKENS
from agentmem.models.extraction import ExtractionResult
from agentmem.pipeline.prompts.extraction import build_extraction_messages
from datetime import datetime


async def extract_from_chunk(
        *,
        llm_client,
        chunk_text: str,
        reference_time: datetime,
        existing_predicates: list[str],
) -> ExtractionResult:
    messages = build_extraction_messages(
        chunk_text=chunk_text,
        reference_time=reference_time,
        existing_predicates=existing_predicates,
    )
    return await llm_client.complete_json(
        messages,
        ExtractionResult,
        max_tokens=EXTRACTION_MAX_TOKENS,
    )
