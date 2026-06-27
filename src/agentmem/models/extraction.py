from datetime import datetime

from pydantic import (
    BaseModel,
    Field,
)


class ExtractedFact(BaseModel):
    source_name: str
    target_name: str
    predicate: str
    fact: str
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    evidence: str | None = None


class CarryOverEntity(BaseModel):
    uuid: str
    name: str
    summary: str


class EntityExtractLLMItem(BaseModel):
    name: str
    summary: str
    id: str | None = None


class EntityExtractLLMResponse(BaseModel):
    entities: list[EntityExtractLLMItem] = Field(default_factory=list)


class EntityExtractChange(BaseModel):
    name: str
    summary: str
    uuid: str | None = None


class EntityExtractResult(BaseModel):
    changes: list[EntityExtractChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
