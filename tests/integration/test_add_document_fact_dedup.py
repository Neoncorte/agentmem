import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    count_relationships,
    load_document,
)


@pytest.mark.integration
async def test_add_document_merges_duplicate_facts(knowledge_base, tenant_id):
    first = await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )
    facts_after_first = await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO")

    second = await knowledge_base.add_document(
        load_document("lignum_followup.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    facts_after_second = await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO")
    assert second.facts_merged >= 1 or facts_after_second == facts_after_first
    assert first.facts_created >= 1
