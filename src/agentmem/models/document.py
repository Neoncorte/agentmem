from agentmem.models.common import validate_source_actor
from agentmem.models.enums import (
    ContentType,
    DocumentStatus,
    SourceType,
)
from datetime import datetime
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from typing import Any


class Document(BaseModel):
    model_config = ConfigDict(frozen=True)

    uuid: str
    tenant_id: str
    title: str | None = None
    content_type: ContentType
    source_type: SourceType
    source_actor: str | None = None
    content_hash: str
    ingested_at: datetime
    reference_time: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)
    status: DocumentStatus
    chunk_count: int = Field(ge=1)


class DocumentCreate(BaseModel):
    title: str | None = None
    content_type: ContentType = ContentType.MARKDOWN
    source_type: SourceType = SourceType.FILE
    source_actor: str | None = None
    content_hash: str
    reference_time: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    status: DocumentStatus = DocumentStatus.PENDING
    chunk_count: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _validate_source_actor(self) -> "DocumentCreate":
        validate_source_actor(self.source_type.value, self.source_actor)
        return self

    @field_validator("content_hash")
    @classmethod
    def _content_hash_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content_hash must be non-empty")
        return value


class DocumentUpdate(BaseModel):
    title: str | None = None
    metadata: dict[str, Any] | None = None
    status: DocumentStatus | None = None
    chunk_count: int | None = Field(default=None, ge=1)
