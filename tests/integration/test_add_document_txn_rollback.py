import pytest
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    load_document,
)

from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.pipeline import ingest as ingest_module


@pytest.mark.integration
async def test_add_document_rolls_back_graph_on_persist_failure(
    knowledge_base, graph_store, tenant_id, monkeypatch
):
    preexisting = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Preexisting Entity",
            summary="Entity created before failed ingest.",
        ),
    )

    async def _exploding_persist(_tx, _plan):
        raise RuntimeError("simulated Neo4j write failure")

    monkeypatch.setattr(ingest_module, "persist_ingest_plan", _exploding_persist)

    with pytest.raises(RuntimeError, match="simulated Neo4j write failure"):
        await knowledge_base.add_document(
            load_document("company_info.json"),
            tenant_id=tenant_id,
            content_type=ContentType.JSON,
            source_type=SourceType.FILE,
            reference_time=REFERENCE_TIME,
        )

    assert await count_nodes(knowledge_base._graph, tenant_id, "Document") == 0
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 0

    unchanged = await graph_store.get_entity(tenant_id, preexisting.uuid)
    assert unchanged.canonical_name == "Preexisting Entity"
