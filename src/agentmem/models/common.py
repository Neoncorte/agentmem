from agentmem.models.errors import AgentMemValidationError


def require_tenant_id(tenant_id: str) -> str:
    """Strip-check non-empty tenant_id; raise AgentMemValidationError if missing."""
    normalized = tenant_id.strip() if tenant_id else ""
    if not normalized:
        raise AgentMemValidationError("tenant_id is required and must be non-empty")
    return normalized


_SOURCE_TYPES_REQUIRING_ACTOR = frozenset(
    {"user_message", "agent_message", "agent_document"},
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
