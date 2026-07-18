from agentmem.clients.protocols import EmbedderClient
from agentmem.config import ENTITY_EXTRACT_HINT_SEARCH_LIMIT
from agentmem.models.extraction import CarryOverEntity
from agentmem.models.search import EntityHit
from agentmem.search.entities import search_entities_hybrid
from neo4j import AsyncSession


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
        session: AsyncSession,
        *,
        tenant_id: str,
        chunk_text: str,
        embedder_client: EmbedderClient,
) -> list[EntityHit]:
    query_embedding = (await embedder_client.embed([chunk_text]))[0]
    return await search_entities_hybrid(
        session,
        tenant_id=tenant_id,
        query=chunk_text,
        query_embedding=query_embedding,
        limit=ENTITY_EXTRACT_HINT_SEARCH_LIMIT,
        allowed_chunk_uuids=None,
    )
