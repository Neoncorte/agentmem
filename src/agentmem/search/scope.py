from agentmem.models.errors import AgentMemValidationError
from agentmem.models.search import SearchScope

_ALL_SCOPES: list[SearchScope] = ["chunks", "facts", "entities"]


def resolve_search_scope(search_scope: list[SearchScope] | None) -> list[SearchScope]:
    if search_scope is None:
        return list(_ALL_SCOPES)
    if not search_scope:
        raise AgentMemValidationError("search_scope must not be empty")
    return list(search_scope)


def validate_search_params(
        *,
        limit: int,
        graph_hop_seed_k: int,
        min_fuzzy_score: float | None = None,
) -> None:
    if limit <= 0:
        raise AgentMemValidationError("limit must be positive")
    if graph_hop_seed_k < 0:
        raise AgentMemValidationError("graph_hop_seed_k must be non-negative")
    if min_fuzzy_score is not None and not 0.0 <= min_fuzzy_score <= 1.0:
        raise AgentMemValidationError("min_fuzzy_score must be between 0.0 and 1.0")
