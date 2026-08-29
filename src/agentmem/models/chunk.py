from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)


class Chunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    uuid: str
    tenant_id: str
    document_uuid: str
    index: int = Field(ge=0)
    chunk_total: int = Field(ge=1)
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkCreate(BaseModel):
    document_uuid: str
    index: int = Field(ge=0)
    chunk_total: int = Field(ge=1)
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkUpdate(BaseModel):
    content: str | None = None
    metadata: dict[str, Any] | None = None
