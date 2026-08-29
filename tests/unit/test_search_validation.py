import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.search.scope import validate_search_params


def test_validate_search_params_rejects_non_positive_limit():
    with pytest.raises(AgentMemValidationError, match="limit must be positive"):
        validate_search_params(limit=0, graph_hop_seed_k=3)


def test_validate_search_params_rejects_negative_graph_hop_seed_k():
    with pytest.raises(AgentMemValidationError, match="graph_hop_seed_k must be non-negative"):
        validate_search_params(limit=10, graph_hop_seed_k=-1)


def test_validate_search_params_rejects_invalid_min_fuzzy_score():
    with pytest.raises(AgentMemValidationError, match="min_fuzzy_score"):
        validate_search_params(limit=10, graph_hop_seed_k=3, min_fuzzy_score=1.5)
