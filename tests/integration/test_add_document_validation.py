import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_add_document_records_validation_soft_failures(knowledge_base, tenant_id):
    content = load_document("validation_sample.md")

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Validation sample",
        reference_time=REFERENCE_TIME,
    )

    assert report.document_uuid
    assert report.facts_rejected >= 1 or len(report.warnings) >= 1
    assert any("reject" in warning.lower() for warning in report.warnings)

    doc = await knowledge_base.get_document(tenant_id, report.document_uuid)
    assert doc.uuid == report.document_uuid
