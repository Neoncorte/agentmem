"""Compact JSON Schema serialization for LLM prompt instructions."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema


class _CompactLLMJsonSchema(GenerateJsonSchema):
    """Pydantic JSON schema generator tuned for LLM prompt suffixes."""

    def field_title_should_be_set(self, schema: Any) -> bool:
        del schema
        return False

    def model_title_should_be_set(self, schema: Any) -> bool:
        del schema
        return False

    def dataclass_title_should_be_set(self, schema: Any) -> bool:
        del schema
        return False

    def default_schema(self, schema: Any) -> dict[str, Any]:
        if "schema" in schema:
            return self.generate_inner(schema["schema"])
        return self.generate_inner(schema)


def _strip_llm_schema_noise(value: Any) -> None:
    if isinstance(value, dict):
        value.pop("title", None)
        value.pop("default", None)
        for nested in value.values():
            _strip_llm_schema_noise(nested)
    elif isinstance(value, list):
        for nested in value:
            _strip_llm_schema_noise(nested)


def compact_llm_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Build a token-efficient JSON Schema dict for LLM system prompt suffixes."""
    schema = model.model_json_schema(
        schema_generator=_CompactLLMJsonSchema,
        union_format="primitive_type_array",
        mode="validation",
    )
    _strip_llm_schema_noise(schema)
    return schema
