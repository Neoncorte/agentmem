from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)


class DomainVocabulary(BaseModel):
    """Optional recommended entity types and predicates for LLM ingest hints."""

    model_config = ConfigDict(frozen=True)

    recommended_entity_types: list[str] = Field(default_factory=list)
    recommended_predicates: list[str] = Field(default_factory=list)

    def has_entity_types(self) -> bool:
        return bool(self.recommended_entity_types)

    def has_predicates(self) -> bool:
        return bool(self.recommended_predicates)

    def is_empty(self) -> bool:
        return not self.has_entity_types() and not self.has_predicates()
