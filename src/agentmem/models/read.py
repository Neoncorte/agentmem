from datetime import datetime

from pydantic import (
    BaseModel,
    Field,
)

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.search import (
    EntitySummary,
    SourceCitation,
)


class EntityFactSummary(BaseModel):
    fact_uuid: str
    fact: str
    predicate: str
    source_entity: EntitySummary
    target_entity: EntitySummary


class EntityWithFacts(BaseModel):
    uuid: str
    canonical_name: str
    qualifier: str = ""
    summary: str = ""
    entity_type: str | None = None
    aliases: list[str] = Field(default_factory=list)
    facts: list[EntityFactSummary] = Field(default_factory=list)


class FactWithProvenance(BaseModel):
    fact_uuid: str
    fact: str
    predicate: str
    source_entity: EntitySummary
    target_entity: EntitySummary
    created_at: datetime
    source_citations: list[SourceCitation] = Field(default_factory=list)


class DocumentReference(BaseModel):
    document_uuid: str
    document_title: str | None = None
    source_type: str
    source_actor: str | None = None


class ChunkDetail(BaseModel):
    chunk_uuid: str
    chunk_index: int
    chunk_total: int
    label: str
    content: str
    document: DocumentReference


class DocumentWithContent(BaseModel):
    uuid: str
    title: str | None = None
    content_type: ContentType
    source_type: SourceType
    source_actor: str | None = None
    ingested_at: datetime
    reference_time: datetime
    metadata: dict[str, object] = Field(default_factory=dict)
    chunk_count: int
    content: str = ""
