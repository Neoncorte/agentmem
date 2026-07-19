"""Coerce common LLM JSON quirks before Pydantic validation."""

from typing import Any

# Optional metadata fields where JSON null is valid; models often emit the string "null".
_NULLABLE_LLM_FIELD_NAMES = frozenset({"id", "action", "entity_type"})


def is_null_sentinel(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower() == "null"


def normalize_llm_null_sentinels(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                None
                if key in _NULLABLE_LLM_FIELD_NAMES and is_null_sentinel(item)
                else normalize_llm_null_sentinels(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [normalize_llm_null_sentinels(item) for item in value]
    return value
