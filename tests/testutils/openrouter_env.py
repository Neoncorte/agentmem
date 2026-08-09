"""OpenRouter defaults and env parsing for local record/replay workflows."""

from __future__ import annotations

import json
import os
from typing import Any

DEFAULT_LLM_MODEL = "xiaomi/mimo-v2.5-pro"
DEFAULT_LLM_MODEL_PROVIDER: dict[str, Any] | None = {
    "order": ["xiaomi/fp8"],
    "allow_fallbacks": False,
}
DEFAULT_SMALL_LLM_MODEL_PROVIDER: dict[str, Any] | None = None
DEFAULT_EMBEDDING_MODEL = "qwen/qwen3-embedding-8b"
DEFAULT_EMBEDDING_MODEL_PROVIDER: dict[str, Any] | None = None
DEFAULT_EMBEDDING_DIMENSIONS = 4096


def provider_from_env(
        name: str,
        default: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Parse OpenRouter ``provider`` JSON from an env var, or return *default*."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return json.loads(raw)
