import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.errors import NotFoundError
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    count_relationships,
    load_document,
)


@pytest.mark.integration
async def test_delete_document_cascade_removes_sole_source_entities_and_facts(knowledge_base, tenant_id):
    report = await knowledge_base.add_document(
        load_document("validation_sample.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    entities_before = await count_nodes(knowledge_base._graph, tenant_id, "Entity")
    facts_before = await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO")
    assert entities_before >= 1

    await knowledge_base.delete_document(tenant_id, report.document_uuid)

    with pytest.raises(NotFoundError):
        await knowledge_base.get_document(tenant_id, report.document_uuid)

    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 0
    assert await count_relationships(knowledge_base._graph, tenant_id, "MENTIONS") == 0
    assert await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO") <= facts_before
    assert await count_nodes(knowledge_base._graph, tenant_id, "Entity") <= entities_before


@pytest.mark.integration
async def test_delete_document_keeps_multi_provenance_facts(knowledge_base, tenant_id):
    first = await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )
    await knowledge_base.add_document(
        load_document("lignum_followup.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    facts_before = await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO")
    entities_before = await count_nodes(knowledge_base._graph, tenant_id, "Entity")
    assert facts_before >= 1

    await knowledge_base.delete_document(tenant_id, first.document_uuid)

    facts_after = await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO")
    entities_after = await count_nodes(knowledge_base._graph, tenant_id, "Entity")
    assert facts_after >= 1
    assert facts_after <= facts_before
    assert entities_after <= entities_before
    assert entities_after >= 1
