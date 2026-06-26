from agentmem.graph.utils import node_to_dict
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from neo4j import AsyncSession


async def search_entities(
        session: AsyncSession,
        *,
        tenant_id: str,
        query_embedding: list[float],
        limit: int,
) -> list[EntityHit]:
    result = await session.run(
        """
        CALL db.index.vector.queryNodes('entity_name_embedding', $limit, $query_embedding)
        YIELD node AS e, score
        WHERE e.tenant_id = $tenant_id
        RETURN e, score
        ORDER BY score DESC
        """,
        limit=limit,
        query_embedding=query_embedding,
        tenant_id=tenant_id,
    )
    records = await result.data()
    hits: list[EntityHit] = []
    for record in records:
        data = node_to_dict(record["e"])
        hits.append(
            EntityHit(
                entity=EntitySummary(
                    uuid=data["uuid"],
                    canonical_name=data["canonical_name"],
                    summary=data.get("summary") or "",
                    entity_type=data.get("entity_type"),
                ),
                score=float(record["score"]),
            ),
        )
    return hits
