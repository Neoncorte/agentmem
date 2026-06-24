class AgentMemError(Exception):
    """Base exception for agentmem library errors."""

    def __init__(self, message: str, *, tenant_id: str | None = None) -> None:
        super().__init__(message)
        self.tenant_id = tenant_id


class AgentMemValidationError(AgentMemError):
    """Validation failed before any graph write."""


class TenantIngestBusyError(AgentMemError):
    """Another add_document is active for this tenant."""

    def __init__(
            self,
            message: str,
            *,
            tenant_id: str,
            active_document_uuid: str | None = None,
    ) -> None:
        super().__init__(message, tenant_id=tenant_id)
        self.active_document_uuid = active_document_uuid


class NotFoundError(AgentMemError):
    """Resource not found within tenant scope."""

    def __init__(
            self,
            message: str,
            *,
            tenant_id: str,
            resource_type: str,
            uuid: str,
    ) -> None:
        super().__init__(message, tenant_id=tenant_id)
        self.resource_type = resource_type
        self.uuid = uuid
