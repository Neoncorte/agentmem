import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    get_document_promoted_metadata,
    load_document,
)


@pytest.mark.integration
async def test_add_document_promotes_index_keys_to_document_properties(knowledge_base, tenant_id):
    report = await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        metadata={
            "country": "South Korea",
            "industry": "BIOTECHNOLOGY",
            "internal_only": "hidden",
        },
        index_keys=["country", "industry"],
        reference_time=REFERENCE_TIME,
    )

    country = await get_document_promoted_metadata(
        knowledge_base._graph,
        tenant_id,
        report.document_uuid,
        "country",
    )
    industry = await get_document_promoted_metadata(
        knowledge_base._graph,
        tenant_id,
        report.document_uuid,
        "industry",
    )
    hidden = await get_document_promoted_metadata(
        knowledge_base._graph,
        tenant_id,
        report.document_uuid,
        "internal_only",
    )

    assert country == "South Korea"
    assert industry == "BIOTECHNOLOGY"
    assert hidden is None
