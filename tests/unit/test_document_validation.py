import pytest
from pydantic import ValidationError

from agentmem.models.document import DocumentCreate
from agentmem.models.enums import SourceType
from agentmem.models.errors import AgentMemValidationError


def test_document_create_allows_file_without_source_actor():
    doc = DocumentCreate(content_hash="abc123", source_type=SourceType.FILE)
    assert doc.source_actor is None


@pytest.mark.parametrize(
    "source_type",
    [SourceType.USER_MESSAGE, SourceType.AGENT_MESSAGE, SourceType.AGENT_DOCUMENT],
)
def test_document_create_requires_source_actor_for_messages(source_type):
    with pytest.raises(AgentMemValidationError, match="source_actor is required"):
        DocumentCreate(content_hash="abc123", source_type=source_type)


@pytest.mark.parametrize(
    "source_type",
    [SourceType.USER_MESSAGE, SourceType.AGENT_MESSAGE, SourceType.AGENT_DOCUMENT],
)
def test_document_create_rejects_blank_source_actor(source_type):
    with pytest.raises(AgentMemValidationError, match="source_actor is required"):
        DocumentCreate(
            content_hash="abc123",
            source_type=source_type,
            source_actor="   ",
        )


def test_document_create_rejects_empty_content_hash():
    with pytest.raises(ValidationError, match="content_hash must be non-empty"):
        DocumentCreate(content_hash="   ")
