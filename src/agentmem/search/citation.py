from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.enums import SourceType
from agentmem.models.search import SourceCitation


def format_source_citation(
        document: Document,
        chunk: Chunk,
        *,
        citation_format: str = "compact",
) -> SourceCitation:
    part_suffix = ""
    if chunk.chunk_total > 1 or citation_format != "compact":
        part_suffix = f", part {chunk.index + 1} of {chunk.chunk_total}"

    title_or_uuid = document.title or document.uuid
    source_type = document.source_type
    if source_type == SourceType.FILE:
        label = f"{title_or_uuid}{part_suffix}"
    elif source_type == SourceType.USER_MESSAGE:
        label = f"User {document.source_actor}{part_suffix}"
    elif source_type == SourceType.AGENT_MESSAGE:
        label = f"Agent {document.source_actor}{part_suffix}"
    elif source_type == SourceType.AGENT_DOCUMENT:
        label = f"Agent {document.source_actor} document{part_suffix}"
    else:
        label = f"{title_or_uuid}{part_suffix}"

    return SourceCitation(
        document_uuid=document.uuid,
        document_title=document.title,
        source_type=document.source_type.value,
        source_actor=document.source_actor,
        chunk_uuid=chunk.uuid,
        chunk_index=chunk.index,
        chunk_total=chunk.chunk_total,
        label=label,
    )
