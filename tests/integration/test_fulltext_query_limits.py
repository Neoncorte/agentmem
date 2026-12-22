import pytest

from agentmem.graph.schema import (
    CHUNK_SEARCH_FIELD_COUNT,
    ENTITY_SEARCH_FIELD_COUNT,
    FACT_SEARCH_FIELD_COUNT,
)
from agentmem.models.entity import EntityCreate
from agentmem.search.entities import _entity_fts_hits
from agentmem.search.facts import _fact_fts_hits


@pytest.mark.integration
@pytest.mark.parametrize(
    "query",
    [
        "OR family receptors",
        "Receptor family, Portland OR",
        "receptor " + " ".join(f"filler{index}" for index in range(2500)),
        "receptor " + " ".join(f"a{index}-b{index}/c{index}" for index in range(500)),
        "receptor " * 3000,
        "receptor " + "".join(chr(0x4E00 + index) for index in range(1500)),
    ],
    ids=["leading-or", "trailing-or", "many-terms", "compound-terms", "repeats", "ideographs"],
)
async def test_fulltext_search_accepts_any_text(knowledge_base, graph_store, tenant_id, query):
    created = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Receptor", summary="Receptor family."),
    )

    async with knowledge_base._graph.session() as session:
        await (await session.run("CALL db.awaitIndexes(60)")).consume()
        hits = await _entity_fts_hits(
            session, tenant_id=tenant_id, query=query, limit=10, allowed_chunk_uuids=None
        )
        await _fact_fts_hits(
            session, tenant_id=tenant_id, query=query, limit=10, allowed_chunk_uuids=None
        )

    # "receptor" may be dropped from an over-limit query, but never from a short one.
    if len(query) < 100:
        assert [hit.uuid for hit in hits] == [created.uuid]


@pytest.mark.integration
async def test_field_counts_match_fulltext_indexes(knowledge_base):
    async with knowledge_base._graph.session() as session:
        result = await session.run("SHOW FULLTEXT INDEXES YIELD name, properties")
        counts = {record["name"]: len(record["properties"]) async for record in result}

    assert counts == {
        "chunk_content": CHUNK_SEARCH_FIELD_COUNT,
        "entity_search": ENTITY_SEARCH_FIELD_COUNT,
        "fact_search": FACT_SEARCH_FIELD_COUNT,
    }
