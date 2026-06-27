from datetime import datetime
from pydantic import (
    BaseModel,
    Field,
)
from typing import Literal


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
    entity_type: str | None = None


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


class EntityClassifyCandidate(BaseModel):
    uuid: str
    name: str
    summary: str
    entity_type: str | None = None


class EntityClassifyLLMItem(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    id: str | None = None
    name: str
    summary: str
    entity_type: str | None = None


class EntityClassifyLLMResponse(BaseModel):
    entities: list[EntityClassifyLLMItem] = Field(default_factory=list)


class ClassifiedEntityChange(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    uuid: str
    name: str
    summary: str
    entity_type: str | None = None


class EntityClassifyResult(BaseModel):
    target_entities: list[CarryOverEntity] = Field(default_factory=list)
    classified: list[ClassifiedEntityChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
