"""Unit tests for MCP runtime helpers."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.search.scope import resolve_search_scope as resolve_kb_search_scope
from agentmem_mcp.config import Settings
from agentmem_mcp.runtime import _build_llm_client, _replay_mode, resolve_tenant_id
from agentmem_mcp.tools import MCP_DEFAULT_SEARCH_SCOPE


def _settings(**overrides: object) -> Settings:
    defaults = {
        "neo4j_uri": "bolt://localhost:7687",
        "neo4j_user": "neo4j",
        "neo4j_password": "password",
        "tenant_id": "tenant-a",
        "embedding_dimensions": 1536,
        "enable_ingest": False,
        "openai_api_key": "test-key",
        "openai_base_url": None,
        "llm_model": "test-model",
        "small_llm_model": "test-small-model",
        "embedding_model": "test-embedding",
        "mcp_host": "127.0.0.1",
        "mcp_port": 8000,
        "lock_tenant": True,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_replay_mode_defaults_to_live(monkeypatch):
    monkeypatch.delenv("AGENTMEM_FIXTURE_MODE", raising=False)
    assert _replay_mode() is False


def test_replay_mode_honors_explicit_replay(monkeypatch):
    monkeypatch.setenv("AGENTMEM_FIXTURE_MODE", "replay")
    assert _replay_mode() is True


def test_build_llm_client_live_does_not_import_tests(monkeypatch):
    monkeypatch.delenv("AGENTMEM_FIXTURE_MODE", raising=False)
    with patch.dict("sys.modules", {"tests.helpers": None}):
        client = _build_llm_client(_settings())
    assert client.__class__.__name__ == "OpenAIJsonObjectClient"


def test_resolve_tenant_id_uses_configured_when_missing():
    settings = _settings(tenant_id="tenant-a", lock_tenant=True)
    assert resolve_tenant_id(settings, None) == "tenant-a"
    assert resolve_tenant_id(settings, "   ") == "tenant-a"


def test_resolve_tenant_id_rejects_override_when_locked():
    settings = _settings(tenant_id="tenant-a", lock_tenant=True)
    with pytest.raises(AgentMemValidationError, match="tenant_id override is not allowed"):
        resolve_tenant_id(settings, "tenant-b")


def test_resolve_tenant_id_allows_override_when_unlocked():
    settings = _settings(tenant_id="tenant-a", lock_tenant=False)
    assert resolve_tenant_id(settings, "tenant-b") == "tenant-b"


def test_mcp_default_search_scope_excludes_chunks():
    assert resolve_kb_search_scope(MCP_DEFAULT_SEARCH_SCOPE) == ["entities", "facts"]


def test_mcp_default_search_scope_rejects_empty_list():
    with pytest.raises(AgentMemValidationError, match="search_scope must not be empty"):
        resolve_kb_search_scope([])
