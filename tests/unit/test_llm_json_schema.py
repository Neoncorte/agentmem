import json

from agentmem.clients.llm_json_schema import compact_llm_json_schema
from agentmem.models.extraction import EntityClassifyLLMResponse


def test_compact_llm_json_schema_uses_primitive_type_array_for_nullable_fields():
    schema = compact_llm_json_schema(EntityClassifyLLMResponse)
    qualifier = schema["$defs"]["EntityClassifyLLMItem"]["properties"]["qualifier"]
    assert qualifier == {"type": ["string", "null"]}


def test_compact_llm_json_schema_omits_title_and_default():
    schema = compact_llm_json_schema(EntityClassifyLLMResponse)
    serialized = json.dumps(schema)

    assert "title" not in serialized
    assert "default" not in serialized


def test_compact_llm_json_schema_is_smaller_than_default_pydantic_schema():
    compact_size = len(json.dumps(compact_llm_json_schema(EntityClassifyLLMResponse)))
    default_size = len(json.dumps(EntityClassifyLLMResponse.model_json_schema()))
    assert compact_size < default_size
