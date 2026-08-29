import json

from agentmem.models.enums import ContentType
from agentmem.pipeline.normalize import (
    flatten_json_to_yaml_like,
    normalize_content,
)


def test_flatten_json_sorts_keys_and_uses_yaml_like_format():
    obj = {"b": 2, "a": {"z": 1, "y": [3, 1]}}
    text = flatten_json_to_yaml_like(obj)
    assert text.splitlines() == [
        "a:",
        "  y:",
        "    - 3",
        "    - 1",
        "  z: 1",
        "b: 2",
    ]


def test_normalize_content_json_is_deterministic():
    payload = {"city": "Daejeon", "name": "Lignum Inc.", "tags": ["a", "b"]}
    content = json.dumps(payload)
    first = normalize_content(content, ContentType.JSON)
    second = normalize_content(content, ContentType.JSON)
    assert first == second
    assert "city: Daejeon" in first
    assert "name: Lignum Inc." in first
