import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    load_document,
)


@pytest.mark.integration
async def test_add_document_merges_existing_entity_by_normalized_name(knowledge_base, tenant_id):
    first = await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        title="Lignum profile",
        reference_time=REFERENCE_TIME,
    )
    entities_after_first = await count_nodes(knowledge_base._graph, tenant_id, "Entity")

    second = await knowledge_base.add_document(
        load_document("lignum_followup.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Lignum follow-up",
        reference_time=REFERENCE_TIME,
    )

    entities_after_second = await count_nodes(knowledge_base._graph, tenant_id, "Entity")
    assert (
            second.entities_merged >= 1
            or second.facts_merged >= 1
            or second.entities_created == 0
    )
    assert entities_after_second >= entities_after_first
    assert first.entities_created >= 1
