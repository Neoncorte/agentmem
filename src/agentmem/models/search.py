from datetime import datetime
from pydantic import (
    BaseModel,
    Field,
)
from typing import Literal

SearchScope = Literal["chunks", "facts", "entities"]


class SearchFilters(BaseModel):
    """Placeholder for Phase 4 pre-filtering; ignored in Phase 1."""

    source_type: list[str] | None = None
    source_actor: str | None = None
    document_metadata: dict[str, object] | None = None
    entity_types: list[str] | None = None
    entity_uuids: list[str] | None = None
    predicates: list[str] | None = None
    as_of: datetime | None = None
    document_uuids: list[str] | None = None
    chunk_uuids: list[str] | None = None


class SourceCitation(BaseModel):
    document_uuid: str
    document_title: str | None = None
    source_type: str
    source_actor: str | None = None
    chunk_uuid: str
    chunk_index: int
    chunk_total: int
    label: str


class ChunkHit(BaseModel):
    chunk_uuid: str
    content: str
    snippet: str | None = None
    score: float
    matched_via: list[str] = Field(default_factory=list)
    citation: SourceCitation


class EntitySummary(BaseModel):
    uuid: str
    canonical_name: str
    summary: str = ""
    entity_type: str | None = None


class EntityHit(BaseModel):
    entity: EntitySummary
    score: float


class FactHit(BaseModel):
    fact_uuid: str
    fact: str
    predicate: str
    source_entity: EntitySummary
    target_entity: EntitySummary
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    score: float
    source: SourceCitation
    source_chunk: ChunkHit | None = None


class SearchResults(BaseModel):
    chunks: list[ChunkHit] = Field(default_factory=list)
    facts: list[FactHit] = Field(default_factory=list)
    entities: list[EntityHit] = Field(default_factory=list)
    total_candidates: int = 0
    latency_ms: float = 0.0
