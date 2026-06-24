import pytest

from agentmem.graph.schema import _schema_statements


@pytest.mark.integration
async def test_apply_schema_creates_expected_indexes(neo4j_driver):
    async with neo4j_driver.session() as session:
        for statement in _schema_statements(1536):
            await session.run(statement)

        result = await session.run("SHOW INDEXES YIELD name RETURN collect(name) AS names")
        record = await result.single()
        names = set(record["names"])

    expected = {
        "document_content_hash",
        "chunk_by_document",
        "document_source_type",
        "document_source_actor",
        "entity_aliases",
        "fact_hash",
        "entity_name_embedding",
        "fact_embedding",
        "chunk_content",
        "entity_search",
        "fact_search",
    }
    assert expected.issubset(names)


@pytest.mark.integration
async def test_apply_schema_is_idempotent(knowledge_base, neo4j_driver):
    del knowledge_base
    async with neo4j_driver.session() as session:
        before = await session.run("SHOW INDEXES YIELD name RETURN count(name) AS count")
        before_count = (await before.single())["count"]

        for statement in _schema_statements(1536):
            await session.run(statement)

        after = await session.run("SHOW INDEXES YIELD name RETURN count(name) AS count")
        after_count = (await after.single())["count"]

    assert after_count == before_count
