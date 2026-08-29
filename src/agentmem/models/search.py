from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from agentmem.models.common import (
    as_utc,
    validate_index_keys,
)

SearchScope = Literal["chunks", "facts", "entities"]


class DateRange(BaseModel):
    """Inclusive UTC bounds for document anchor time; at least one boundary required.

    Naive ``datetime`` values are interpreted as UTC. Callers should pass UTC+0 at
    ingest and search; non-UTC aware values are normalized to UTC.
    """

    start: datetime | None = None
    end: datetime | None = None

    @field_validator("start", "end", mode="before")
    @classmethod
    def _normalize_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return as_utc(value)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "DateRange":
        if self.start is None and self.end is None:
            raise ValueError("DateRange requires at least one of start or end")
        return self


class SearchFilters(BaseModel):
    """Document provenance pre-filter and structured-hit constraints (Step 8)."""

    source_type: list[str] | None = None
    source_actor: str | None = None
    document_metadata: dict[str, str | int | float | bool] | None = None
    entity_types: list[str] | None = None
    entity_uuids: list[str] | None = None
    predicates: list[str] | None = None
    document_uuids: list[str] | None = None
    chunk_uuids: list[str] | None = None
    reference_time_range: DateRange | None = None

    @model_validator(mode="after")
    def _validate_document_metadata(self) -> "SearchFilters":
        if not self.document_metadata:
            return self
        validate_index_keys(list(self.document_metadata.keys()))
        for key, value in self.document_metadata.items():
            if isinstance(value, (dict, list)):
                raise ValueError(
                    f"document_metadata[{key!r}] must be a primitive scalar "
                    f"(str, int, float, bool), not {type(value).__name__}",
                )
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError(
                    f"document_metadata[{key!r}] must be str, int, float, or bool",
                )
        return self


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
    qualifier: str = ""
    summary: str = ""
    entity_type: str | None = None


class EntityHit(BaseModel):
    entity: EntitySummary
    score: float
    matched_via: list[str] = Field(default_factory=list)
    vector_score: float | None = None


class FactHit(BaseModel):
    fact_uuid: str
    fact: str
    predicate: str
    source_entity: EntitySummary
    target_entity: EntitySummary
    score: float
    matched_via: list[str] = Field(default_factory=list)
    vector_score: float | None = None
    source_chunk: ChunkHit | None = Field(
        default=None,
        description=(
            "Best provenance chunk for UI display (Step 9); populated when "
            "'facts' is in effective search scope. Citation lives on "
            "source_chunk.citation."
        ),
    )


class SearchResults(BaseModel):
    chunks: list[ChunkHit] = Field(default_factory=list)
    facts: list[FactHit] = Field(default_factory=list)
    entities: list[EntityHit] = Field(default_factory=list)
    total_candidates: int = 0
    latency_ms: float = 0.0
