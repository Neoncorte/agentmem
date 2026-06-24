from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


class Fact(BaseModel):
    model_config = ConfigDict(frozen=True)

    uuid: str
    tenant_id: str
    source_entity_uuid: str
    target_entity_uuid: str
    predicate: str
    fact: str
    fact_embedding: list[float] | None = None
    fact_hash: str | None = None
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    expired_at: datetime | None = None
    reference_time: datetime | None = None
    created_at: datetime
    source_chunk_uuids: list[str]


class FactCreate(BaseModel):
    source_entity_uuid: str
    target_entity_uuid: str
    predicate: str
    fact: str
    source_chunk_uuids: list[str] = Field(min_length=1)
    fact_embedding: list[float] | None = None
    fact_hash: str | None = None
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    expired_at: datetime | None = None
    reference_time: datetime | None = None

    @field_validator("source_chunk_uuids")
    @classmethod
    def _non_empty_provenance(cls, value: list[str]) -> list[str]:
        if not value or not any(chunk_uuid.strip() for chunk_uuid in value):
            raise ValueError("source_chunk_uuids must contain at least one non-empty UUID")
        return value


class FactUpdate(BaseModel):
    predicate: str | None = None
    fact: str | None = None
    fact_embedding: list[float] | None = None
    fact_hash: str | None = None
    valid_at: datetime | None = None
    invalid_at: datetime | None = None
    expired_at: datetime | None = None
    reference_time: datetime | None = None
    source_chunk_uuids: list[str] | None = None

    @field_validator("source_chunk_uuids")
    @classmethod
    def _non_empty_provenance(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and not any(chunk_uuid.strip() for chunk_uuid in value):
            raise ValueError("source_chunk_uuids must contain at least one non-empty UUID")
        return value
