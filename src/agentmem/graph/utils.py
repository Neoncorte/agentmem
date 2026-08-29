import json
from datetime import (
    UTC,
    datetime,
)
from typing import Any

from neo4j.time import DateTime as Neo4jDateTime


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def to_python_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, Neo4jDateTime):
        return value.to_native()
    raise TypeError(f"Unsupported datetime value: {type(value)!r}")


def serialize_metadata(metadata: dict[str, Any]) -> str:
    return json.dumps(metadata)


def deserialize_metadata(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        if not value:
            return {}
        return json.loads(value)
    raise TypeError(f"Unsupported metadata value: {type(value)!r}")


def node_to_dict(node: Any) -> dict[str, Any]:
    data = dict(node)
    for key in ("ingested_at", "reference_time", "created_at", "updated_at"):
        if key in data:
            data[key] = to_python_datetime(data[key])
    for key in ("valid_at", "invalid_at", "expired_at"):
        if key in data:
            data[key] = to_python_datetime(data[key])
    if "metadata" in data:
        data["metadata"] = deserialize_metadata(data["metadata"])
    return data


def relationship_to_dict(relationship: Any) -> dict[str, Any]:
    data = dict(relationship)
    for key in ("created_at", "valid_at", "invalid_at", "expired_at", "reference_time"):
        if key in data:
            data[key] = to_python_datetime(data[key])
    return data
