import pytest

from agentmem.models.entity import EntityCreate
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import FactCreate


@pytest.mark.integration
async def test_delete_entity_cascades_incident_facts(knowledge_base, graph_store, tenant_id):
    source = await graph_store.create_entity(tenant_id, EntityCreate(canonical_name="Alice"))
    target = await graph_store.create_entity(tenant_id, EntityCreate(canonical_name="Bob"))
    fact = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=source.uuid,
            target_entity_uuid=target.uuid,
            predicate="knows",
            fact="Alice knows Bob",
            source_chunk_uuids=["chunk-uuid-1"],
        ),
    )

    await graph_store.delete_entity(tenant_id, source.uuid)

    with pytest.raises(NotFoundError):
        await graph_store.get_entity(tenant_id, source.uuid)
    with pytest.raises(NotFoundError):
        await graph_store.get_fact(tenant_id, fact.uuid)

    remaining_target = await graph_store.get_entity(tenant_id, target.uuid)
    assert remaining_target.canonical_name == "Bob"
