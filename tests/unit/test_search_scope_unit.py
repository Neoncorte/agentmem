import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.search.scope import resolve_search_scope


def test_resolve_search_scope_defaults_to_all_channels():
    assert resolve_search_scope(None) == ["chunks", "facts", "entities"]


def test_resolve_search_scope_returns_requested_subset():
    assert resolve_search_scope(["chunks"]) == ["chunks"]
    assert resolve_search_scope(["entities", "facts"]) == ["entities", "facts"]


def test_resolve_search_scope_rejects_empty_list():
    with pytest.raises(AgentMemValidationError, match="search_scope must not be empty"):
        resolve_search_scope([])
