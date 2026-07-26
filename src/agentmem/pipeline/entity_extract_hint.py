from agentmem.clients.protocols import EmbedderClient
from agentmem.config import ENTITY_EXTRACT_HINT_SEARCH_LIMIT
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.extraction import CarryOverEntity
from agentmem.models.search import EntityHit
from agentmem.search.service import search as run_search


def build_entity_extract_carry_over_hint(
        prev_chunk_entities: list[CarryOverEntity],
        search_hits: list[EntityHit],
) -> list[CarryOverEntity]:
    seen_uuids: set[str] = set()
    hint: list[CarryOverEntity] = []

    for entity in prev_chunk_entities:
        hint.append(entity)
        seen_uuids.add(entity.uuid)

    for hit in search_hits:
        entity_uuid = hit.entity.uuid
        if entity_uuid in seen_uuids:
            continue
        hint.append(
            CarryOverEntity(
                uuid=entity_uuid,
                name=hit.entity.canonical_name,
                qualifier=hit.entity.qualifier,
                summary=hit.entity.summary,
                entity_type=hit.entity.entity_type,
            ),
        )
        seen_uuids.add(entity_uuid)

    return hint


async def search_entity_extract_hint(
        graph: GraphSessionFactory,
        *,
        tenant_id: str,
        chunk_text: str,
        embedder_client: EmbedderClient,
) -> list[EntityHit]:
    results = await run_search(
        graph,
        embedder_client,
        chunk_text,
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=ENTITY_EXTRACT_HINT_SEARCH_LIMIT,
        graph_hop_seed_k=0,
        materialize_chunk_hits=False,
    )
    return results.entities
