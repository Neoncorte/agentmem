import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.read.service import get_entity_with_facts


@pytest.mark.parametrize("facts_limit", [0, -1])
async def test_get_entity_with_facts_rejects_non_positive_facts_limit(facts_limit):
    with pytest.raises(AgentMemValidationError, match="facts_limit must be positive"):
        await get_entity_with_facts(
            object(),  # type: ignore[arg-type]
            "tenant",
            "00000000-0000-4000-8000-000000000001",
            facts_limit=facts_limit,
        )
