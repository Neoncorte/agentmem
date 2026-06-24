from pydantic import (
    BaseModel,
    Field,
)


class IngestReport(BaseModel):
    document_uuid: str = ""
    status: str = "stub"
    entities_created: int = 0
    entities_merged: int = 0
    facts_created: int = 0
    facts_merged: int = 0
    facts_invalidated: int = 0
    facts_rejected: int = 0
    warnings: list[str] = Field(default_factory=list)
    processing_time_ms: float = 0.0
