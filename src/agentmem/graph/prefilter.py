from agentmem.models.search import (
    DateRange,
    SearchFilters,
)
from neo4j import AsyncSession

_METADATA_PRIMITIVE = (str, int, float, bool)


def filters_require_pre_filter(filters: SearchFilters | None) -> bool:
    if filters is None:
        return False
    if (
            filters.source_type
            or filters.source_actor
            or filters.document_metadata
            or filters.document_uuids
            or filters.chunk_uuids
    ):
        return True
    return filters.reference_time_range is not None


def reference_time_predicate(date_range: DateRange) -> tuple[str, dict[str, object]]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    if date_range.start is not None:
        clauses.append("d.reference_time >= $reference_time_start")
        params["reference_time_start"] = date_range.start
    if date_range.end is not None:
        clauses.append("d.reference_time <= $reference_time_end")
        params["reference_time_end"] = date_range.end
    return " AND ".join(clauses), params


def _metadata_predicate(
        key: str,
        value: str | int | float | bool,
        *,
        index: int,
) -> tuple[str, dict[str, object]]:
    param = f"metadata_{index}"
    prop = f"metadata_{key}"
    return f"d.{prop} = ${param}", {param: value}


def _build_document_predicates(
        filters: SearchFilters,
) -> tuple[list[str], dict[str, object], int]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    metadata_predicate_count = 0

    if filters.source_type:
        clauses.append("d.source_type IN $source_types")
        params["source_types"] = filters.source_type

    if filters.source_actor is not None:
        clauses.append("d.source_actor = $source_actor")
        params["source_actor"] = filters.source_actor

    if filters.document_uuids:
        clauses.append("d.uuid IN $document_uuids")
        params["document_uuids"] = filters.document_uuids

    if filters.document_metadata:
        for index, (key, value) in enumerate(filters.document_metadata.items()):
            if not isinstance(value, _METADATA_PRIMITIVE):
                continue
            clause, clause_params = _metadata_predicate(key, value, index=index)
            clauses.append(clause)
            params.update(clause_params)
            metadata_predicate_count += 1

    if filters.reference_time_range is not None:
        time_clause, time_params = reference_time_predicate(filters.reference_time_range)
        if time_clause:
            clauses.append(time_clause)
            params.update(time_params)

    return clauses, params, metadata_predicate_count


async def resolve_allowed_chunk_uuids(
        session: AsyncSession,
        *,
        tenant_id: str,
        filters: SearchFilters,
) -> frozenset[str]:
    doc_clauses, params, metadata_predicate_count = _build_document_predicates(filters)
    params["tenant_id"] = tenant_id

    if filters.document_metadata and metadata_predicate_count == 0:
        return frozenset()

    if doc_clauses:
        where_doc = " AND ".join(doc_clauses)
        query = f"""
        MATCH (d:Document {{tenant_id: $tenant_id}})
        WHERE {where_doc}
        MATCH (c:Chunk {{tenant_id: $tenant_id, document_uuid: d.uuid}})
        RETURN DISTINCT c.uuid AS chunk_uuid
        """
    else:
        query = """
        MATCH (c:Chunk {tenant_id: $tenant_id})
        RETURN DISTINCT c.uuid AS chunk_uuid
        """

    if filters.chunk_uuids:
        params["chunk_uuids"] = filters.chunk_uuids
        if doc_clauses:
            query = f"""
            MATCH (d:Document {{tenant_id: $tenant_id}})
            WHERE {where_doc}
            MATCH (c:Chunk {{tenant_id: $tenant_id, document_uuid: d.uuid}})
            WHERE c.uuid IN $chunk_uuids
            RETURN DISTINCT c.uuid AS chunk_uuid
            """
        else:
            query = """
            MATCH (c:Chunk {tenant_id: $tenant_id})
            WHERE c.uuid IN $chunk_uuids
            RETURN DISTINCT c.uuid AS chunk_uuid
            """

    result = await session.run(query, params)
    records = await result.data()
    return frozenset(record["chunk_uuid"] for record in records)
