import json

import pytest

from agentmem.devtools.openrouter_env import (
    DEFAULT_LLM_MODEL_PROVIDER,
    provider_from_env,
)


def test_provider_from_env_returns_default_when_unset(monkeypatch):
    monkeypatch.delenv("OPENAI_MODEL_PROVIDER", raising=False)
    assert provider_from_env("OPENAI_MODEL_PROVIDER", DEFAULT_LLM_MODEL_PROVIDER) == (
        DEFAULT_LLM_MODEL_PROVIDER
    )


def test_provider_from_env_parses_json_override(monkeypatch):
    override = {"order": ["groq"], "allow_fallbacks": False}
    monkeypatch.setenv("OPENAI_MODEL_PROVIDER", json.dumps(override))
    assert provider_from_env("OPENAI_MODEL_PROVIDER", DEFAULT_LLM_MODEL_PROVIDER) == override


def test_default_llm_provider_disables_openrouter_fallbacks():
    assert DEFAULT_LLM_MODEL_PROVIDER is not None
    assert DEFAULT_LLM_MODEL_PROVIDER["allow_fallbacks"] is False
