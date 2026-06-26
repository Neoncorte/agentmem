from agentmem.graph.utils import (
    node_to_dict,
    relationship_to_dict,
    to_python_datetime,
)
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import (
    EntitySummary,
    FactHit,
    SourceCitation,
)
from agentmem.search.citation import format_source_citation
from neo4j import AsyncSession


async def _citation_for_chunk(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
) -> SourceCitation | None:
    result = await session.run(
        """
        MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
        MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
        RETURN c, d
        """,
        chunk_uuid=chunk_uuid,
        tenant_id=tenant_id,
    )
    record = await result.single()
    if record is None:
        return None
    chunk = Chunk.model_validate(node_to_dict(record["c"]))
    document = Document.model_validate(node_to_dict(record["d"]))
    return format_source_citation(document, chunk)


async def search_facts(
        session: AsyncSession,
        *,
        tenant_id: str,
        query_embedding: list[float],
        limit: int,
) -> list[FactHit]:
    vector_result = await session.run(
        """
        CALL db.index.vector.queryRelationships('fact_embedding', $limit, $query_embedding)
        YIELD relationship AS rel, score
        WHERE rel.tenant_id = $tenant_id
        RETURN rel.uuid AS fact_uuid, score
        ORDER BY score DESC
        """,
        limit=limit,
        query_embedding=query_embedding,
        tenant_id=tenant_id,
    )
    vector_records = await vector_result.data()
    hits: list[FactHit] = []
    for vector_record in vector_records:
        fact_uuid = vector_record["fact_uuid"]
        score = float(vector_record["score"])
        fact_result = await session.run(
            """
            MATCH (a:Entity {tenant_id: $tenant_id})
                  -[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]
                  ->(b:Entity {tenant_id: $tenant_id})
            RETURN r, a, b
            """,
            tenant_id=tenant_id,
            fact_uuid=fact_uuid,
        )
        record = await fact_result.single()
        if record is None:
            continue
        rel = relationship_to_dict(record["r"])
        source_data = node_to_dict(record["a"])
        target_data = node_to_dict(record["b"])
        source_chunks = rel.get("source_chunk_uuids") or []
        citation: SourceCitation
        if source_chunks:
            found = await _citation_for_chunk(session, tenant_id, source_chunks[0])
            citation = found or SourceCitation(
                document_uuid="",
                document_title=None,
                source_type="file",
                source_actor=None,
                chunk_uuid=source_chunks[0],
                chunk_index=0,
                chunk_total=1,
                label=source_chunks[0],
            )
        else:
            citation = SourceCitation(
                document_uuid="",
                document_title=None,
                source_type="file",
                source_actor=None,
                chunk_uuid="",
                chunk_index=0,
                chunk_total=1,
                label="",
            )
        hits.append(
            FactHit(
                fact_uuid=rel["uuid"],
                fact=rel["fact"],
                predicate=rel["predicate"],
                source_entity=EntitySummary(
                    uuid=source_data["uuid"],
                    canonical_name=source_data["canonical_name"],
                    summary=source_data.get("summary") or "",
                    entity_type=source_data.get("entity_type"),
                ),
                target_entity=EntitySummary(
                    uuid=target_data["uuid"],
                    canonical_name=target_data["canonical_name"],
                    summary=target_data.get("summary") or "",
                    entity_type=target_data.get("entity_type"),
                ),
                valid_at=to_python_datetime(rel.get("valid_at")),
                invalid_at=to_python_datetime(rel.get("invalid_at")),
                score=score,
                source=citation,
                source_chunk=None,
            ),
        )
    return hits
