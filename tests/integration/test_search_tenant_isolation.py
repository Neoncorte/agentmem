import pytest
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)

from agentmem.models.enums import (
    ContentType,
    SourceType,
)


@pytest.mark.integration
async def test_search_results_are_isolated_by_tenant(knowledge_base):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id="tenant-search-a",
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    visible = await knowledge_base.search(
        "Lignum South Korea",
        tenant_id="tenant-search-a",
        limit=5,
    )
    hidden = await knowledge_base.search(
        "Lignum South Korea",
        tenant_id="tenant-search-b",
        limit=5,
    )

    assert visible.total_candidates >= 1
    assert hidden.total_candidates == 0
    assert hidden.chunks == []
    assert hidden.entities == []
    assert hidden.facts == []
