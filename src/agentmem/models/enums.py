from enum import Enum


class ContentType(str, Enum):
    MARKDOWN = "markdown"
    JSON = "json"


class SourceType(str, Enum):
    FILE = "file"
    USER_MESSAGE = "user_message"
    AGENT_MESSAGE = "agent_message"
    TOOL_INGEST = "tool_ingest"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
