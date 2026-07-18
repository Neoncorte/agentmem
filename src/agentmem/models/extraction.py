from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)
from typing import Literal


class CarryOverEntity(BaseModel):
    uuid: str
    name: str
    qualifier: str
    summary: str
    entity_type: str | None = None


class EntityExtractLLMItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    action: Literal["unchanged", "update"] | None = None
    name: str | None = None
    qualifier: str | None = None


class EntityExtractLLMResponse(BaseModel):
    entities: list[EntityExtractLLMItem] = Field(default_factory=list)


class EntityExtractChange(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    uuid: str | None = None
    name: str | None = None
    qualifier: str | None = None


class EntityExtractResult(BaseModel):
    changes: list[EntityExtractChange] = Field(default_factory=list)
    carry_over_hint: list[CarryOverEntity] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EntityClassifyCandidate(BaseModel):
    uuid: str
    name: str
    qualifier: str
    summary: str
    entity_type: str | None = None
    similarity_score: float | None = None


class EntityClassifyLLMItem(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    id: str | None = None
    name: str
    qualifier: str
    entity_type: str | None = None


class EntityClassifyLLMResponse(BaseModel):
    entities: list[EntityClassifyLLMItem] = Field(default_factory=list)


class ClassifiedEntityChange(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    uuid: str
    name: str
    qualifier: str
    entity_type: str | None = None


class EntityClassifyResult(BaseModel):
    target_entities: list[CarryOverEntity] = Field(default_factory=list)
    classified: list[ClassifiedEntityChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CarryOverFact(BaseModel):
    uuid: str
    fact: str
    predicate: str
    source_uuid: str
    target_uuid: str


class FactExtractLLMItem(BaseModel):
    fact: str
    source: str
    target: str
    id: str | None = None


class FactExtractLLMResponse(BaseModel):
    facts: list[FactExtractLLMItem] = Field(default_factory=list)


class FactExtractChange(BaseModel):
    fact: str
    source_uuid: str
    target_uuid: str
    uuid: str | None = None


class FactExtractResult(BaseModel):
    changes: list[FactExtractChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FactClassifyCandidate(BaseModel):
    uuid: str
    fact: str
    predicate: str
    source_uuid: str
    target_uuid: str
    similarity_score: float | None = None


class FactClassifyLLMItem(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    id: str | None = None
    fact: str
    predicate: str


class FactClassifyLLMResponse(BaseModel):
    facts: list[FactClassifyLLMItem] = Field(default_factory=list)


class ClassifiedFactChange(BaseModel):
    action: Literal["insert", "update", "unchanged"]
    uuid: str
    fact: str
    predicate: str
    source_uuid: str
    target_uuid: str


class FactClassifyResult(BaseModel):
    target_facts: list[CarryOverFact] = Field(default_factory=list)
    classified: list[ClassifiedFactChange] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
