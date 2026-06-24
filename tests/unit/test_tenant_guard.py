import pytest

from agentmem.models.common import require_tenant_id
from agentmem.models.errors import AgentMemValidationError


def test_require_tenant_id_accepts_non_empty():
    assert require_tenant_id("tenant-a") == "tenant-a"


def test_require_tenant_id_strips_whitespace():
    assert require_tenant_id("  tenant-a  ") == "tenant-a"


@pytest.mark.parametrize("tenant_id", ["", "   ", None])
def test_require_tenant_id_rejects_missing(tenant_id):
    with pytest.raises(AgentMemValidationError, match="tenant_id is required"):
        require_tenant_id(tenant_id)
