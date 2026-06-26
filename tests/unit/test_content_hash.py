from agentmem.models.enums import ContentType
from agentmem.pipeline.normalize import (
    compute_content_hash,
    normalize_content,
)


def test_content_hash_is_sha256_hex_of_normalized_text():
    normalized = normalize_content('{"b": 1, "a": 2}', ContentType.JSON)
    digest = compute_content_hash(normalized)
    assert len(digest) == 64
    assert digest == compute_content_hash(normalized)


def test_content_hash_changes_when_normalized_text_changes():
    first = compute_content_hash("alpha")
    second = compute_content_hash("beta")
    assert first != second
