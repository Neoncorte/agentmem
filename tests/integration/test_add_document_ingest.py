import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import EntityExtractResult
from agentmem.pipeline import ingest as ingest_module
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    count_relationships,
    list_facts_for_tenant,
    list_entity_names,
    load_document,
    load_expected,
)


@pytest.mark.integration
async def test_add_document_ingests_json_happy_path(knowledge_base, graph_store, tenant_id):
    expected = load_expected("company_info.yaml")
    content = load_document("company_info.json")

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        title="Lignum company profile",
        reference_time=REFERENCE_TIME,
    )

    assert report.document_uuid
    assert report.entities_created >= 1
    assert report.facts_created >= 1
    assert report.facts_merged >= 0
    assert report.facts_rejected == 0
    assert report.processing_time_ms >= 0

    doc = await graph_store.get_document(tenant_id, report.document_uuid)
    assert doc.chunk_count == 1
    assert doc.title == "Lignum company profile"

    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)
    assert len(chunks) == 1
    assert chunks[0].index == 0
    assert chunks[0].chunk_total == 1
    assert "Lignum Inc." in chunks[0].content

    entity_names = await list_entity_names(knowledge_base._graph, tenant_id)
    for spec in expected["entities"]:
        target = spec["match"]["canonical_name"]
        assert target in entity_names

    assert await count_nodes(knowledge_base._graph, tenant_id, "Document") == 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == 1
    assert await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO") >= 1
    assert await count_relationships(knowledge_base._graph, tenant_id, "MENTIONS") >= 1

    async with knowledge_base._graph.session() as session:
        result = await session.run(
            """
            MATCH (e:Entity {tenant_id: $tenant_id})
            RETURN e.qualifier AS qualifier
            """,
            tenant_id=tenant_id,
        )
        qualifiers = [record["qualifier"] for record in await result.data()]
    assert qualifiers
    assert all(str(qualifier).strip() for qualifier in qualifiers)

    for spec in expected["facts"]:
        matches = [
            fact
            for fact in await list_facts_for_tenant(knowledge_base._graph, tenant_id)
            if fact["source_name"] == spec["source"]
               and fact["target_name"] == spec["target"]
               and (
                       spec.get("predicate") is None
                       or fact["predicate"] == spec["predicate"]
               )
        ]
        assert matches, spec
        fact = matches[0]
        for fragment in spec.get("fact_contains", []):
            assert fragment in fact["fact"]


@pytest.mark.integration
async def test_add_document_ingests_markdown_happy_path(knowledge_base, graph_store, tenant_id):
    content = load_document("neoncorte_about.md")

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Neoncorte About",
        reference_time=REFERENCE_TIME,
    )

    assert report.document_uuid
    assert report.entities_created >= 1
    assert report.facts_created >= 1
    assert report.facts_merged >= 0
    assert report.facts_rejected == 0

    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)
    assert len(chunks) == 1
    assert "Neoncorte Bio" in chunks[0].content


@pytest.mark.integration
async def test_add_document_empty_target_entity_set_skips_fact_branch(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    async def _empty_extract(**kwargs):
        del kwargs
        return EntityExtractResult(changes=[], carry_over_hint=[], warnings=[])

    monkeypatch.setattr(
        ingest_module,
        "extract_entities_from_chunk",
        _empty_extract,
    )

    report = await knowledge_base.add_document(
        load_document("neoncorte_about.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    assert report.document_uuid
    assert report.entities_created == 0
    assert report.facts_created == 0
    assert report.facts_merged == 0
    assert await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO") == 0
