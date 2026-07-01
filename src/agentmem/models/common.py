import re

from agentmem.models.errors import AgentMemValidationError
from datetime import (
    UTC,
    datetime,
)

_INDEX_KEY_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def require_tenant_id(tenant_id: str) -> str:
    """Strip-check non-empty tenant_id; raise AgentMemValidationError if missing."""
    normalized = tenant_id.strip() if tenant_id else ""
    if not normalized:
        raise AgentMemValidationError("tenant_id is required and must be non-empty")
    return normalized


_SOURCE_TYPES_REQUIRING_ACTOR = frozenset(
    {"user_message", "agent_message", "agent_document"},
)


def validate_index_keys(
        index_keys: list[str] | None,
        *,
        tenant_id: str | None = None,
) -> None:
    """Reject index_keys that are unsafe for dynamic Cypher property names."""
    if not index_keys:
        return
    for key in index_keys:
        if not _INDEX_KEY_RE.match(key):
            raise AgentMemValidationError(
                f"Invalid index_key {key!r}: must match {_INDEX_KEY_RE.pattern}",
                tenant_id=tenant_id,
            )


def validate_source_actor(
        source_type: str,
        source_actor: str | None,
        *,
        tenant_id: str | None = None,
) -> None:
    """Require non-empty source_actor for user_message, agent_message, and agent_document."""
    if source_type not in _SOURCE_TYPES_REQUIRING_ACTOR:
        return
    if not source_actor or not source_actor.strip():
        raise AgentMemValidationError(
            f"source_actor is required when source_type is {source_type!r}",
            tenant_id=tenant_id,
        )


def as_utc(value: datetime) -> datetime:
    """Return a UTC-aware datetime; naive values are treated as UTC wall time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
