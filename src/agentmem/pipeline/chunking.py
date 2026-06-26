from dataclasses import dataclass


@dataclass(frozen=True)
class ChunkDraft:
    index: int
    chunk_total: int
    content: str


def build_single_chunk(normalized_text: str) -> ChunkDraft:
    return ChunkDraft(index=0, chunk_total=1, content=normalized_text)
