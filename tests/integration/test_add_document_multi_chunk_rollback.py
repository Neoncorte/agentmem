import pytest

from agentmem.graph import documents as graph_documents
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.pipeline import ingest as ingest_module
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    document_exists,
    load_document,
)


@pytest.mark.integration
async def test_add_document_multi_chunk_compensating_rollback(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    preexisting = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Preexisting Entity",
            summary="Entity created before failed multi-chunk ingest.",
        ),
    )

    call_count = 0
    original_persist = ingest_module._persist_tx

    async def _fail_on_second_chunk(tx, plan):
        nonlocal call_count
        call_count += 1
        if call_count >= 2:
            raise RuntimeError("simulated failure on chunk 1 persist")
        await original_persist(tx, plan)

    monkeypatch.setattr(ingest_module, "_persist_tx", _fail_on_second_chunk)

    with pytest.raises(RuntimeError, match="simulated failure on chunk 1 persist"):
        await knowledge_base.add_document(
            load_document("multi_section_long.md"),
            tenant_id=tenant_id,
            content_type=ContentType.MARKDOWN,
            source_type=SourceType.FILE,
            reference_time=REFERENCE_TIME,
        )

    assert await count_nodes(knowledge_base._graph, tenant_id, "Document") == 0
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 0

    unchanged = await graph_store.get_entity(tenant_id, preexisting.uuid)
    assert unchanged.canonical_name == "Preexisting Entity"

    async with knowledge_base._graph.session() as session:
        result = await session.run(
            """
            MATCH (d:Document {tenant_id: $tenant_id})
            RETURN count(d) AS count
            """,
            tenant_id=tenant_id,
        )
        assert (await result.single())["count"] == 0

    assert not await document_exists(knowledge_base._graph, tenant_id, "should-not-exist")


@pytest.mark.integration
async def test_add_document_multi_chunk_rollback_failure_preserves_original_error(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    call_count = 0
    original_persist = ingest_module._persist_tx

    async def _fail_on_second_chunk(tx, plan):
        nonlocal call_count
        call_count += 1
        if call_count >= 2:
            raise RuntimeError("simulated failure on chunk 1 persist")
        await original_persist(tx, plan)

    async def _fail_rollback(session, rollback_tenant_id, document_uuid):
        raise RuntimeError("compensating delete failed")

    monkeypatch.setattr(ingest_module, "_persist_tx", _fail_on_second_chunk)
    monkeypatch.setattr(graph_documents, "delete_document", _fail_rollback)

    with pytest.raises(RuntimeError, match="simulated failure on chunk 1 persist") as exc_info:
        await knowledge_base.add_document(
            load_document("multi_section_long.md"),
            tenant_id=tenant_id,
            content_type=ContentType.MARKDOWN,
            source_type=SourceType.FILE,
            reference_time=REFERENCE_TIME,
        )

    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "compensating delete failed" in str(exc_info.value.__cause__)
