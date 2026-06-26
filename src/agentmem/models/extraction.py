from datetime import datetime

from pydantic import (
    BaseModel,
    Field,
)


class ExtractedEntity(BaseModel):
    name: str
    entity_type: str | None = None
    summary: str = ""
    mentions: list[str] = Field(default_factory=list)


class ExtractedFact(BaseModel):
    source_name: str
    target_name: str
    predicate: str
    fact: str
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    evidence: str | None = None


class ExtractionResult(BaseModel):
    entities: list[ExtractedEntity] = Field(default_factory=list)
    facts: list[ExtractedFact] = Field(default_factory=list)
