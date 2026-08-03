import hashlib
import json
import re
import unicodedata

from agentmem.models.enums import ContentType
from agentmem.models.errors import AgentMemValidationError

_WHITESPACE_RE = re.compile(r"[^\S\n]+")
_TRAILING_SPACE_RE = re.compile(r"[ \t]+$", re.MULTILINE)
_LINKED_IMAGE_RE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_HAS_IMAGE_RE = re.compile(
    r"(?:\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\))",
)


def _strip_markdown_images(text: str) -> str:
    without_linked = _LINKED_IMAGE_RE.sub("", text)
    return _IMAGE_RE.sub("", without_linked)


def normalize_markdown(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in normalized.split("\n"):
        without_images = _strip_markdown_images(line)
        collapsed = _WHITESPACE_RE.sub(" ", without_images)
        trimmed = _TRAILING_SPACE_RE.sub("", collapsed)
        if not trimmed and _HAS_IMAGE_RE.search(line):
            continue
        lines.append(trimmed)
    return "\n".join(lines)


def _format_scalar(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:  # NaN
            return "null"
        if value == float("inf"):
            return ".inf"
        if value == float("-inf"):
            return "-.inf"
        text = repr(value)
        if text.endswith(".0"):
            return text[:-2]
        return text
    if isinstance(value, str):
        if value == "" or re.search(r"[:#\[\]{}&*!|>'\"%@`]", value) or value.strip() != value:
            return json.dumps(value, ensure_ascii=False)
        return value
    return json.dumps(value, ensure_ascii=False)


def _flatten_value(value: object, indent: int, lines: list[str]) -> None:
    prefix = " " * indent
    if isinstance(value, dict):
        if not value:
            lines.append(f"{prefix}{{}}")
            return
        for key in sorted(value.keys(), key=str):
            child = value[key]
            if isinstance(child, (dict, list)):
                lines.append(f"{prefix}{key}:")
                _flatten_value(child, indent + 2, lines)
            else:
                lines.append(f"{prefix}{key}: {_format_scalar(child)}")
        return
    if isinstance(value, list):
        if not value:
            lines.append(f"{prefix}[]")
            return
        for item in value:
            if isinstance(item, (dict, list)):
                lines.append(f"{prefix}-")
                _flatten_value(item, indent + 2, lines)
            else:
                lines.append(f"{prefix}- {_format_scalar(item)}")
        return
    lines.append(f"{prefix}{_format_scalar(value)}")


def flatten_json_to_yaml_like(obj: object) -> str:
    lines: list[str] = []
    if isinstance(obj, dict):
        for key in sorted(obj.keys(), key=str):
            child = obj[key]
            if isinstance(child, (dict, list)):
                lines.append(f"{key}:")
                _flatten_value(child, 2, lines)
            else:
                lines.append(f"{key}: {_format_scalar(child)}")
    elif isinstance(obj, list):
        _flatten_value(obj, 0, lines)
    else:
        lines.append(_format_scalar(obj))
    return "\n".join(lines)


def normalize_content(content: str, content_type: ContentType | str) -> str:
    if isinstance(content_type, str):
        content_type = ContentType(content_type)
    if content_type == ContentType.MARKDOWN:
        return normalize_markdown(content)
    if content_type == ContentType.JSON:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise AgentMemValidationError(f"Invalid JSON content: {exc}") from exc
        return flatten_json_to_yaml_like(parsed)
    raise AgentMemValidationError(f"Unsupported content_type: {content_type!r}")


def compute_content_hash(normalized_text: str) -> str:
    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


def normalize_entity_name(name: str) -> str:
    collapsed = _WHITESPACE_RE.sub(" ", name.strip())
    return collapsed.lower()


def entity_embedding_text(canonical_name: str, qualifier: str = "") -> str:
    """Text embedded into ``Entity.name_embedding``: name plus optional qualifier."""
    name = canonical_name.strip()
    qualifier_text = qualifier.strip()
    if name and qualifier_text:
        return f"{name} {qualifier_text}"
    return name or qualifier_text


def normalize_predicate(raw: str) -> str:
    return raw.strip().upper()


def compute_fact_hash(fact_text: str) -> str:
    normalized = normalize_entity_name(fact_text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
