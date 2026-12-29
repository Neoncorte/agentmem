import pytest
from tests.helpers import REFERENCE_TIME

from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
    EntityExtractResult,
)


class _StopIngest(Exception):
    pass


@pytest.mark.integration
async def test_foreign_rename_reaches_classification_as_insert(
    knowledge_base,
    graph_store,
    tenant_id,
    monkeypatch,
):
    pfizer = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Pfizer", summary="Pharma."),
    )
    seen: dict = {}

    async def _extract(**kwargs):
        del kwargs
        return EntityExtractResult(
            changes=[
                EntityExtractChange(
                    action="update",
                    uuid=pfizer.uuid,
                    name="Eli Lilly",
                    qualifier="Pharma company.",
                ),
            ],
            carry_over_hint=[
                CarryOverEntity(
                    uuid=pfizer.uuid,
                    name="Pfizer",
                    qualifier="",
                    summary="Pharma.",
                    entity_type="Company",
                ),
            ],
        )

    async def _classify(**kwargs):
        seen.update(kwargs)
        raise _StopIngest

    monkeypatch.setattr("agentmem.pipeline.ingest.extract_entities_from_chunk", _extract)
    monkeypatch.setattr("agentmem.pipeline.ingest.classify_entities_from_chunk", _classify)

    with pytest.raises(_StopIngest):
        await knowledge_base.add_document(
            "Eli Lilly is a pharma company.",
            tenant_id=tenant_id,
            content_type=ContentType.MARKDOWN,
            source_type=SourceType.FILE,
            reference_time=REFERENCE_TIME,
        )

    assert [change.name for change in seen["insert_changes"]] == ["Eli Lilly"]
    assert seen["extract_persist_updates"] == []
    assert seen["resolved_extract"] == []
