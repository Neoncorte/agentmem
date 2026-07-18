from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)


class Entity(BaseModel):
    model_config = ConfigDict(frozen=True)

    uuid: str
    tenant_id: str
    canonical_name: str
    qualifier: str = ""
    summary: str = ""
    name_embedding: list[float] | None = None
    entity_type: str | None = None
    aliases: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class EntityCreate(BaseModel):
    canonical_name: str
    qualifier: str = ""
    summary: str = ""
    name_embedding: list[float] | None = None
    entity_type: str | None = None
    aliases: list[str] = Field(default_factory=list)


class EntityUpdate(BaseModel):
    canonical_name: str | None = None
    qualifier: str | None = None
    summary: str | None = None
    name_embedding: list[float] | None = None
    entity_type: str | None = None
    aliases: list[str] | None = None
