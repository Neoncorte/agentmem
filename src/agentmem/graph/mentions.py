from neo4j import AsyncSession


async def create_mention(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
        entity_uuid: str,
) -> None:
    await session.run(
        """
        MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
        MATCH (e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
        MERGE (c)-[:MENTIONS]->(e)
        """,
        chunk_uuid=chunk_uuid,
        entity_uuid=entity_uuid,
        tenant_id=tenant_id,
    )


async def delete_mentions_for_chunks(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuids: list[str],
) -> list[str]:
    """Delete MENTIONS from chunks; return entity UUIDs that lost a mention."""
    if not chunk_uuids:
        return []
    result = await session.run(
        """
        UNWIND $chunk_uuids AS chunk_uuid
        MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})-[m:MENTIONS]->(e:Entity {tenant_id: $tenant_id})
        WITH collect(DISTINCT e.uuid) AS entity_uuids, m
        DELETE m
        RETURN entity_uuids
        """,
        chunk_uuids=chunk_uuids,
        tenant_id=tenant_id,
    )
    record = await result.single()
    if record is None:
        return []
    return list(record["entity_uuids"])
